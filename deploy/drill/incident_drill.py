#!/usr/bin/env python3
"""Incident drill: ship a deliberately broken release, detect it with the real alarm, roll it back, verify recovery.

It runs in a throwaway copy of this repository and a separate Docker Compose project (claimsense-drill), on its own
ports, so a running ClaimSense stack on the same machine is never touched. It uses the AWS compose file
(deploy/aws/docker-compose.prod.yml) with the observability profile, the same files an operator runs on the server, and
the same steps the runbook gives for rolling back (git checkout <good commit>, docker compose up -d --build).

The scenario ("a bad release that skipped the gate"):
  1. baseline   the good commit runs, a steady stream of triage runs writes results through the API
  2. regression a commit that breaks the one write the agent makes (the result fingerprint), shipped to the API
  3. detection  the 5xx ratio climbs and the real alert ClaimSenseApiHighErrorRate goes pending, then firing
                (its production rule: 5xx above 5% for 10 minutes; nothing was shortened for the drill)
  4. rollback   git checkout of the last good commit and a rebuild of the API
  5. recovery   health, a fresh write, consecutive good runs, the golden gate and the audit chain all verified, then the
                alert clears
It writes a timeline (UTC times and the metric series) as JSON. Needs Docker, git and Python 3.10+; about 35 minutes.

    python deploy/drill/incident_drill.py --out evidence/17-incident-drill-timeline.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PROJECT = "claimsense-drill"
GRAFANA_PORT, PROM_PORT = 3499, 9499
ALERT = "ClaimSenseApiHighErrorRate"
BAD_PATCH_FILE = "platform/api/claimsense_api/triage_result.py"
BAD_OLD = '''    core = {k: v for k, v in body.items() if k != "trace_id"}
    return json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False)'''
# A plausible "tidy-up": sort the citations as a set so their order never changes the fingerprint. A set is not JSON.
BAD_NEW = '''    core = {k: v for k, v in body.items() if k != "trace_id"}
    core["citations"] = set(core["citations"])  # order-independent fingerprint (performance tidy-up)
    return json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False)'''


def now() -> float:
    return time.time()


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Drill:
    def __init__(self, work: Path, out: Path, detect_timeout: int, clear_timeout: int) -> None:
        self.work, self.out = work, out
        self.detect_timeout, self.clear_timeout = detect_timeout, clear_timeout
        self.events: list[dict] = []
        self.t: dict[str, float] = {}
        self.env = {**os.environ, "COMPOSE_PROJECT_NAME": PROJECT, "GRAFANA_HOST_PORT": str(GRAFANA_PORT),
                    "PROMETHEUS_HOST_PORT": str(PROM_PORT), "MSYS_NO_PATHCONV": "1", "PYTHONIOENCODING": "utf-8"}
        self.key = ""
        self.claims: list[str] = []
        self.load_log: list[dict] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- plumbing ----------------------------------------------------------------------------------
    def log(self, msg: str, **kw) -> None:
        ev = {"t": iso(now()), "event": msg, **kw}
        self.events.append(ev)
        print(f"[{ev['t']}] {msg} {kw if kw else ''}", flush=True)

    def sh(self, args: list[str], check: bool = True, cwd: Path | None = None, input_: str | None = None,
           timeout: int = 1800, extra_env: dict | None = None) -> subprocess.CompletedProcess:
        env = {**self.env, **(extra_env or {})}
        r = subprocess.run(args, cwd=cwd or self.work, env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", input=input_, timeout=timeout)
        if check and r.returncode != 0:
            raise RuntimeError(f"{' '.join(args[:6])} failed ({r.returncode}): {(r.stderr or r.stdout)[-600:]}")
        return r

    def recreate_api(self) -> None:
        """Rebuild and replace the API container. Docker can answer 'removal already in progress' while it swaps the
        container, so try again a few times (an operator would just run the same command again)."""
        for attempt in range(1, 4):
            r = self.dc("up", "-d", "--build", "api", check=False, timeout=1800)
            if r.returncode == 0:
                return
            self.log("docker could not replace the API container, trying again", attempt=attempt, detail=(r.stderr or r.stdout)[-160:])
            time.sleep(8)
        raise RuntimeError("could not replace the API container: " + (r.stderr or r.stdout)[-300:])

    def dc(self, *args: str, **kw) -> subprocess.CompletedProcess:
        return self.sh(["docker", "compose", "-f", "deploy/aws/docker-compose.prod.yml", "--env-file", "deploy/aws/.env",
                        *args], **kw)

    def prom(self, query: str) -> list[dict]:
        url = f"http://127.0.0.1:{PROM_PORT}/api/v1/query?" + urllib.parse.urlencode({"query": query})
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                return json.load(r)["data"]["result"]
        except Exception:  # noqa: BLE001  Prometheus not up yet or busy: treat as no data
            return []

    def num(self, query: str) -> float | None:
        res = self.prom(query)
        try:
            v = float(res[0]["value"][1])
            return None if v != v else v
        except (IndexError, KeyError, ValueError):
            return None

    def api_exec(self, code: str, extra: list[str] | None = None) -> subprocess.CompletedProcess:
        return self.dc("exec", "-T", *(extra or []), "api", "python", "-c", code, check=False, timeout=60)

    def api_get(self, path: str) -> int:
        code = ("import os,sys,urllib.request,urllib.error;"
                "r=urllib.request.Request('http://127.0.0.1:3200/api/v1'+sys.argv[1],headers={'Authorization':'Bearer '+os.environ['K']});"
                "\ntry: print(urllib.request.urlopen(r,timeout=10).status)\n"
                "except urllib.error.HTTPError as e: print(e.code)")
        r = self.dc("exec", "-T", "-e", f"K={self.key}", "api", "python", "-c", code, path, check=False, timeout=60)
        try:
            return int(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return 0

    def health_ok(self) -> bool:
        code = ("import urllib.request;"
                "print(urllib.request.urlopen('http://127.0.0.1:3200/api/v1/health',timeout=5).status)")
        r = self.api_exec(code)
        return r.stdout.strip().endswith("200")

    def wait_healthy(self, timeout: int = 180) -> float:
        end = now() + timeout
        while now() < end:
            if self.health_ok():
                return now()
            time.sleep(3)
        raise RuntimeError("the API did not become healthy")

    # -- load: a steady stream of triage runs that write through the API ---------------------------
    def triage_once(self, claim: str) -> bool:
        r = self.dc("run", "--rm", "--no-deps", "-T", "-e", f"CLAIMSENSE_API_KEY={self.key}", "agent", "run", "--claim", claim,
                    "--brain", "mock", "--api", "--write", check=False, input_="", timeout=180)
        return r.returncode == 0

    def start_load(self) -> None:
        self._stop.clear()

        def loop() -> None:
            i = 0
            while not self._stop.is_set():
                claim = self.claims[i % len(self.claims)]
                i += 1
                t0 = now()
                ok = self.triage_once(claim)
                self.load_log.append({"t": iso(t0), "ts": t0, "claim": claim, "ok": ok})
                self._stop.wait(2)

        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def stop_load(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=240)

    def good_since(self, ts: float) -> int:
        n = 0
        for e in reversed(self.load_log):
            if e["ts"] < ts or not e["ok"]:
                break
            n += 1
        return n

    # -- the drill ---------------------------------------------------------------------------------
    def setup(self) -> None:
        self.log("clone the repository into a throwaway folder", work=str(self.work))
        self.sh(["git", "clone", "-q", "--no-hardlinks", str(REPO), str(self.work)], cwd=REPO)
        good = self.sh(["git", "rev-parse", "HEAD"]).stdout.strip()
        self.sh(["git", "config", "user.email", "drill@example.invalid"])
        self.sh(["git", "config", "user.name", "incident drill"])
        self.good = good
        (self.work / "deploy/aws/.env").write_text(
            "SITE_ADDRESS=drill.invalid\nACME_EMAIL=drill@example.invalid\nAWS_DEFAULT_REGION=us-east-1\n", encoding="utf-8")
        self.log("build and start the API", good_commit=good[:7])
        self.dc("up", "-d", "--build", "api", timeout=1800)
        self.wait_healthy()
        logs = self.dc("logs", "api", check=False).stdout
        m = re.search(r"CLAIMSENSE_API_KEY_ALICE_AGENT=(clmsn_\S+)", logs)
        if not m:
            raise RuntimeError("could not find the alice agent key in the API log")
        self.key = m.group(1)
        self.log("create the observability secrets and start Prometheus, Grafana and the agent exporter")
        self.sh([sys.executable, "observability/setup.py", "--aws"], timeout=600)
        self.wait_healthy()
        # only what the drill needs: not caddy (it would bind ports 80/443 and ask Let's Encrypt for a certificate) and not the console
        self.dc("--profile", "observability", "up", "-d", "--build", "api", "agent-exporter", "prometheus", "grafana", timeout=1800)
        self.dc("build", "agent", timeout=1800)
        r = self.dc("run", "--rm", "--no-deps", "-T", "-e", f"CLAIMSENSE_API_KEY={self.key}", "agent", "list", "--api", input_="", timeout=180)
        self.claims = [x.strip() for x in r.stdout.splitlines() if x.strip().startswith("CLM-")]
        if not self.claims:
            raise RuntimeError("the agent key sees no claims")
        for _ in range(40):
            tg = {s["metric"]["job"]: s["value"][1] for s in self.prom("up")}
            if tg.get("api") == "1" and tg.get("agent") == "1":
                break
            time.sleep(5)
        self.log("stack is up", claims=len(self.claims), targets=tg)

    def snapshot(self, label: str) -> dict:
        s = {"label": label, "t": iso(now()),
             "request_rate_per_s": self.num("claimsense:api_requests:rate5m"),
             "error_ratio_5m": self.num("claimsense:api_errors:ratio5m"),
             "p95_latency_s": self.num("claimsense:api_latency_seconds:p95_5m")}
        self.log(f"metrics: {label}", **{k: v for k, v in s.items() if k not in ("label", "t")})
        return s

    def run(self) -> dict:
        snaps: list[dict] = []
        try:
            self.setup()
            self.start_load()
            self.log("baseline: steady triage traffic for 4 minutes")
            time.sleep(240)
            snaps.append(self.snapshot("baseline"))
            baseline_ok = sum(1 for e in self.load_log if e["ok"])
            self.log("baseline runs", ok=baseline_ok, failed=len(self.load_log) - baseline_ok)

            # ---- regression ----
            path = self.work / BAD_PATCH_FILE
            text = path.read_text(encoding="utf-8")
            nl = "\r\n" if "\r\n" in text else "\n"
            old = BAD_OLD.replace("\n", nl)
            if text.count(old) != 1:
                raise RuntimeError("the patch point in triage_result.py changed: update BAD_OLD in the drill")
            path.write_text(text.replace(old, BAD_NEW.replace("\n", nl)), encoding="utf-8", newline="")
            self.sh(["git", "commit", "-q", "-am", "Perf: order-independent result fingerprint (the bad release)"])
            bad = self.sh(["git", "rev-parse", "HEAD"]).stdout.strip()
            ut = self.sh([sys.executable, "-W", "ignore", "-m", "unittest", "tests.test_writeback"],
                         cwd=self.work / "platform/api", check=False, timeout=300)
            self.t["gate_would_have_caught"] = float(ut.returncode != 0)
            self.log("the API unit tests on the bad commit (the gate this drill pretends was skipped)",
                     exit_code=ut.returncode, caught=ut.returncode != 0)
            self.log("deploy the bad release", bad_commit=bad[:7])
            self.t["bad_deploy_start"] = now()
            self.recreate_api()
            self.t["bad_live"] = self.wait_healthy()
            self.log("the bad release is live and answers its health check (impact starts here)")

            # ---- detection ----
            end = now() + self.detect_timeout
            while now() < end:
                time.sleep(15)
                ratio = self.num("claimsense:api_errors:ratio5m")
                if "first_5xx_visible" not in self.t:
                    errs = self.num('sum(claimsense_api_http_requests_total{status=~"5.."})')
                    if errs and errs > 0:
                        self.t["first_5xx_visible"] = now()
                        self.log("first 5xx counted by the API metrics")
                if "ratio_over_5pct" not in self.t and ratio is not None and ratio > 0.05:
                    self.t["ratio_over_5pct"] = now()
                    snaps.append(self.snapshot("error ratio over 5%"))
                states = {s["metric"].get("alertstate") for s in self.prom(f'ALERTS{{alertname="{ALERT}"}}')}
                if "pending" in states and "alert_pending" not in self.t:
                    self.t["alert_pending"] = now()
                    self.log(f"{ALERT} is pending")
                ops = self.prom('ALERTS{alertname="ClaimSenseAgentOperationErrors",alertstate="firing"}')
                if ops and "agent_errors_alert" not in self.t:
                    self.t["agent_errors_alert"] = now()
                    self.log("ClaimSenseAgentOperationErrors is firing (the agent sees its writes fail)")
                if "firing" in states:
                    self.t["alert_firing"] = now()
                    self.log(f"{ALERT} is FIRING: detection")
                    break
            if "alert_firing" not in self.t:
                raise RuntimeError("the alarm never fired within the timeout")
            snaps.append(self.snapshot("alert firing"))

            # ---- rollback (the runbook, section 7) ----
            self.t["rollback_start"] = now()
            self.log("roll back: git checkout of the last good commit and rebuild the API", to=self.good[:7])
            self.sh(["git", "checkout", "-q", self.good])
            self.recreate_api()
            self.t["service_up"] = self.wait_healthy()
            self.log("the rolled-back API answers its health check")

            # ---- verification ----
            fresh_claim = self.claims[0]
            checks = {}
            ok = self.triage_once(fresh_claim)
            checks["fresh_write_succeeds"] = ok
            checks["recorded_result_readable"] = self.api_get(f"/claims/{fresh_claim}/triage-result") == 200
            checks["health_200"] = self.health_ok()
            self.log("first checks after rollback", **checks)
            since = self.t["service_up"]
            for _ in range(60):
                if self.good_since(since) >= 6:
                    break
                time.sleep(5)
            checks["six_consecutive_good_runs"] = self.good_since(since) >= 6
            self.stop_load()
            g = self.dc("run", "--rm", "--no-deps", "-T", "agent", "eval", "--suite", "golden", "--brain", "mock", check=False, input_="", timeout=900)
            checks["golden_gate_passes"] = g.returncode == 0
            a = self.dc("run", "--rm", "--no-deps", "-T", "agent", "audit", "verify", "--file", "/data/agent-audit.jsonl", check=False, input_="", timeout=300)
            checks["audit_chain_intact"] = a.returncode == 0 and "intact" in a.stdout
            checks["no_new_5xx"] = (self.num('sum(increase(claimsense_api_http_requests_total{status=~"5.."}[1m]))') or 0) < 1
            self.log("verification checks", **checks)
            if not all(checks.values()):
                raise RuntimeError(f"verification failed: {checks}")
            self.t["verified"] = now()
            self.log("RECOVERY VERIFIED")
            snaps.append(self.snapshot("verified"))

            # ---- the alarm resolves ----
            self.start_load()
            end = now() + self.clear_timeout
            while now() < end:
                time.sleep(15)
                if not self.prom(f'ALERTS{{alertname="{ALERT}",alertstate="firing"}}'):
                    self.t["alert_cleared"] = now()
                    self.log(f"{ALERT} has cleared")
                    break
            snaps.append(self.snapshot("end"))
            result = {"ok": True, "checks": checks}
        except Exception as e:  # noqa: BLE001  record what happened and still clean up
            self.log("DRILL ERROR", error=str(e)[:500])
            result = {"ok": False, "error": str(e)[:500]}
        finally:
            self.stop_load()
            series = self.collect_series()
            self.write(result, snaps, series)
            self.teardown()
        return result

    def collect_series(self) -> list[dict]:
        if "bad_deploy_start" not in self.t:
            return []
        start = min(self.t.values()) - 300
        out = []
        for name, q in (("request_rate_per_s", "claimsense:api_requests:rate5m"),
                        ("error_ratio_5m", "claimsense:api_errors:ratio5m"),
                        ("p95_latency_s", "claimsense:api_latency_seconds:p95_5m")):
            url = f"http://127.0.0.1:{PROM_PORT}/api/v1/query_range?" + urllib.parse.urlencode(
                {"query": q, "start": start, "end": now(), "step": 30})
            try:
                with urllib.request.urlopen(url, timeout=20) as r:
                    res = json.load(r)["data"]["result"]
                pts = [[iso(float(t)), None if v == "NaN" else round(float(v), 4)] for t, v in (res[0]["values"] if res else [])]
            except Exception:  # noqa: BLE001
                pts = []
            out.append({"series": name, "points": pts})
        return out

    def write(self, result: dict, snaps: list[dict], series: list[dict]) -> None:
        t = self.t

        def d(a: str, b: str) -> int | None:
            return round(t[b] - t[a]) if a in t and b in t else None

        doc = {
            "drill": "bad release shipped, detected by the production alarm, rolled back, recovery verified",
            "result": result,
            "good_commit": getattr(self, "good", "")[:7],
            "alert": ALERT + " (production rule: 5xx ratio above 5% for 10 minutes)",
            "times_utc": {k: iso(v) for k, v in t.items() if k != "gate_would_have_caught"},
            "durations_seconds": {
                "bad_live_to_first_5xx_visible": d("bad_live", "first_5xx_visible"),
                "bad_live_to_ratio_over_5pct": d("bad_live", "ratio_over_5pct"),
                "bad_live_to_alert_pending": d("bad_live", "alert_pending"),
                "time_to_detect_bad_live_to_alert_firing": d("bad_live", "alert_firing"),
                "detect_to_service_restored": d("alert_firing", "service_up"),
                "rollback_start_to_service_restored": d("rollback_start", "service_up"),
                "service_restored_to_verified": d("service_up", "verified"),
                "time_to_verified_recovery_bad_live_to_verified": d("bad_live", "verified"),
                "time_to_verified_recovery_alert_firing_to_verified": d("alert_firing", "verified"),
                "verified_to_alert_cleared": d("verified", "alert_cleared"),
            },
            "unit_tests_would_have_caught_it": bool(t.get("gate_would_have_caught")),
            "load": {"runs": len(self.load_log), "failed": sum(1 for e in self.load_log if not e["ok"]),
                     "failed_between": [min((e["t"] for e in self.load_log if not e["ok"]), default=None),
                                        max((e["t"] for e in self.load_log if not e["ok"]), default=None)]},
            "metric_snapshots": snaps,
            "events": self.events,
            "series": series,
        }
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        self.log("timeline written", path=str(self.out))

    def teardown(self) -> None:
        try:
            self.dc("--profile", "observability", "--profile", "agent", "down", "-v", "--rmi", "local", "--remove-orphans",
                    check=False, timeout=600)
        finally:
            def onerror(func, p, exc):  # noqa: ANN001  git objects are read-only on Windows
                os.chmod(p, stat.S_IWRITE)
                func(p)
            shutil.rmtree(self.work, onerror=onerror, ignore_errors=True)
            self.log("torn down: containers, volumes, images and the throwaway clone removed")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(REPO / "evidence/17-incident-drill-timeline.json"))
    ap.add_argument("--detect-timeout", type=int, default=1800, help="seconds to wait for the alarm (the rule needs 10 minutes)")
    ap.add_argument("--clear-timeout", type=int, default=900, help="seconds to wait for the alarm to clear")
    ap.add_argument("--workdir", help="where to make the throwaway clone (default: a temp folder)")
    a = ap.parse_args()
    if shutil.which("docker") is None or shutil.which("git") is None:
        print("Docker and git are required", file=sys.stderr)
        return 2
    work = Path(a.workdir) if a.workdir else Path(tempfile.mkdtemp(prefix="claimsense-drill-")) / "repo"
    work.parent.mkdir(parents=True, exist_ok=True)
    if work.exists():
        print(f"{work} already exists", file=sys.stderr)
        return 2
    res = Drill(work, Path(a.out), a.detect_timeout, a.clear_timeout).run()
    print("DRILL " + ("COMPLETE" if res.get("ok") else "FAILED"))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
