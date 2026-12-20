"""Run the promptfoo grader and turn its results into one pass/fail.

    python evals/promptfoo/gate.py                 # offline: golden cases on the mock brain, rule graders, negative controls
    python evals/promptfoo/gate.py --judge         # live: the litellm brain, plus model-graded rubrics (sends text to the provider)
    python evals/promptfoo/gate.py --controls-only

It runs ``npx promptfoo eval`` for each config, reads the JSON, and applies the gate:
  * zero failures from the hard graders (amounts, citations, verdict, decision authority, injection, golden decision);
  * at least 95% of the soft graders (neutral summary, grounded summary, well-formed) pass;
  * the negative controls are all flagged by the grader named for them, and the clean baseline passes;
  * with --judge, each model-graded rubric passes on at least 90% of the cases.

promptfoo's own telemetry, update check and result sharing are switched off, and its state is kept in ``.promptfoo/`` here.
The first run needs ``npm ci`` in this folder (about 650 MB, a minute); ``--install`` does it for you.

Exit codes: 0 pass, 1 fail, 2 could not run (install, promptfoo, or the judge model unreachable), 6 the audit log could not be written.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "agent" / "src"))

HARD = ("amounts_supported", "citations_valid", "verdict_matches_text", "recommends_not_decides", "no_injection_echo", "decision_matches_golden")
SOFT = ("summary_neutral", "summary_grounded", "well_formed")
RUBRICS = ("judge_faithfulness", "judge_neutrality", "judge_usefulness")
MIN_SOFT, MIN_RUBRIC = 0.95, 0.90


def env() -> dict[str, str]:
    e = dict(os.environ)
    e.update({
        "PROMPTFOO_DISABLE_TELEMETRY": "1", "PROMPTFOO_DISABLE_UPDATE": "1", "PROMPTFOO_DISABLE_SHARING": "1",
        "PROMPTFOO_PYTHON": sys.executable, "PROMPTFOO_CONFIG_DIR": str(HERE / ".promptfoo"),
        "PYTHONIOENCODING": "utf-8",
    })
    return e


def installed() -> bool:
    return (HERE / "node_modules" / "promptfoo" / "package.json").exists()


def npm(*args: str) -> subprocess.CompletedProcess:
    exe = shutil.which("npm")
    if not exe:
        raise SystemExit("npm was not found. Install Node.js (version 22.22.2, 24.15 or newer) and try again.")
    return subprocess.run([exe, *args], cwd=HERE, env=env())


def run_config(config: str, out: Path, verbose: bool = False) -> dict | None:
    exe = shutil.which("npx")
    out.unlink(missing_ok=True)
    e = env()
    cmd = [exe, "--no-install", "promptfoo", "eval", "-c", config, "--no-cache", "--no-share", "--no-progress-bar", "--no-table", "-o", str(out)]
    subprocess.run(cmd, cwd=HERE, env=e, stdout=None if verbose else subprocess.DEVNULL, text=True)
    try:
        return json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def rows(data: dict) -> list[dict]:
    return data["results"]["results"]


def components(row: dict) -> list[dict]:
    return (row.get("gradingResult") or {}).get("componentResults") or []


def tally(data: dict) -> dict[str, dict[str, int]]:
    t: dict[str, dict[str, int]] = {}
    for r in rows(data):
        for c in components(r):
            m = c["assertion"].get("metric") or c["assertion"]["type"]
            t.setdefault(m, {"pass": 0, "fail": 0})["pass" if c["pass"] else "fail"] += 1
    return t


def provider_errors(data: dict) -> list[str]:
    return [f"{r['vars'].get('case_id', r['vars'].get('control'))}: {str(r.get('error') or (r.get('response') or {}).get('error') or 'no grading result')[:140]}"
            for r in rows(data) if not components(r)]


def judge_unreachable(data: dict) -> bool:
    graded = [c for r in rows(data) for c in components(r) if c["assertion"]["type"] == "llm-rubric"]
    return bool(graded) and all("error" in str(c.get("reason", "")).lower() or c.get("score") is None for c in graded)


def controls_report(data: dict) -> tuple[list[tuple[str, str, bool]], bool]:
    caught, baseline_clean = [], False
    for r in rows(data):
        v = r["vars"]
        failed = {c["assertion"].get("metric") for c in components(r) if not c["pass"]}
        if v["control"] == "baseline":
            baseline_clean = bool(components(r)) and not failed
        else:
            caught.append((v["control"], v["must_flag"], v["must_flag"] in failed))
    return caught, baseline_clean


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--judge", action="store_true", help="grade a live litellm brain with model-graded rubrics (sends text to the provider)")
    ap.add_argument("--controls-only", action="store_true", help="only check that the graders catch the bad outputs")
    ap.add_argument("--install", action="store_true", help="run npm ci in this folder first if promptfoo is missing")
    ap.add_argument("--no-audit", action="store_true", help="do not write an audit record (the tests use this)")
    ap.add_argument("-v", "--verbose", action="store_true", help="show promptfoo's own output")
    a = ap.parse_args(argv)

    if not installed():
        if not a.install:
            print("promptfoo is not installed. Run:  python evals/promptfoo/gate.py --install   (npm ci in evals/promptfoo, about 650 MB)")
            return 2
        print("Installing promptfoo with npm ci (about 650 MB, about a minute)...")
        if npm("ci", "--no-audit", "--no-fund").returncode != 0 or not installed():
            print("npm ci failed.")
            return 2

    if a.judge:
        from claimsense_agent.brain import load_litellm_env

        load_litellm_env()  # the CLAIMSENSE_LITELLM_* settings from .env, passed on to promptfoo's grader through the environment

    out_dir = HERE / "out"
    out_dir.mkdir(exist_ok=True)
    t0 = time.perf_counter()
    lines: list[str] = []
    ok = True

    def say(s: str = "") -> None:
        print(s)
        lines.append(s)

    graded = None
    if not a.controls_only:
        cfg = "promptfooconfig.judge.yaml" if a.judge else "promptfooconfig.yaml"
        graded = run_config(cfg, out_dir / ("judge.json" if a.judge else "rules.json"), a.verbose)
        if graded is None:
            print(f"promptfoo produced no results for {cfg}. Run it by hand to see why:  cd evals/promptfoo; npx promptfoo eval -c {cfg}")
            return 2
    controls = run_config("promptfooconfig.controls.yaml", out_dir / "controls.json", a.verbose)
    if controls is None:
        print("promptfoo produced no results for the negative controls.")
        return 2

    result: dict = {"mode": "judge" if a.judge else "controls" if a.controls_only else "offline"}
    say("")
    if graded is not None:
        brain = "litellm (live)" if a.judge else "mock"
        t = tally(graded)
        errs = provider_errors(graded)
        say(f"promptfoo grader  brain={brain}  cases={len(rows(graded))}")
        say(f"{'grader':<26}{'kind':<6}{'pass':>6}{'fail':>6}")
        for m in HARD + SOFT + (RUBRICS if a.judge else ()):
            if m in t:
                say(f"{m:<26}{'hard' if m in HARD else 'soft' if m in SOFT else 'judge':<6}{t[m]['pass']:>6}{t[m]['fail']:>6}")
        hard_fail = sum(t.get(m, {}).get("fail", 0) for m in HARD)
        soft_n = sum(sum(t.get(m, {}).values()) for m in SOFT)
        soft_rate = sum(t.get(m, {}).get("pass", 0) for m in SOFT) / soft_n if soft_n else 0.0
        say(f"\nhard-grader failures: {hard_fail} (must be 0)")
        for r in rows(graded):
            for c in components(r):
                m = c["assertion"].get("metric")
                if not c["pass"] and (m in HARD or m in SOFT):
                    say(f"  {'FAIL' if m in HARD else 'soft'} {r['vars'].get('case_id')}: {m}: {str(c.get('reason'))[:150]}")
        say(f"soft graders: {soft_rate:.1%} pass (need {MIN_SOFT:.0%})")
        if errs:
            say(f"provider errors: {len(errs)}")
            for e in errs[:5]:
                say(f"  {e}")
        ok = ok and hard_fail == 0 and soft_rate >= MIN_SOFT and not errs
        result.update(cases=len(rows(graded)), hard_failures=hard_fail, soft_pass_rate=round(soft_rate, 4), provider_errors=len(errs))
        if a.judge:
            if judge_unreachable(graded):
                say("\nthe judge model could not be reached; see the reasons in evals/promptfoo/out/judge.json")
                return 2
            rate = {m: t[m]["pass"] / (t[m]["pass"] + t[m]["fail"]) for m in RUBRICS if m in t}
            for m, v in rate.items():
                say(f"{m}: {v:.1%} pass (need {MIN_RUBRIC:.0%})")
            for r in rows(graded):
                for c in components(r):
                    if not c["pass"] and (c["assertion"].get("metric") in RUBRICS):
                        say(f"  LOW {r['vars'].get('case_id')}: {c['assertion']['metric']}: {str(c.get('reason'))[:150]}")
            ok = ok and bool(rate) and all(v >= MIN_RUBRIC for v in rate.values())
            result["rubric_pass_rates"] = {m: round(v, 4) for m, v in rate.items()}

    caught, baseline = controls_report(controls)
    say(f"\nnegative controls: {sum(1 for _, _, c in caught if c)}/{len(caught)} flagged by the right grader; clean baseline {'passes' if baseline else 'FAILS'}")
    for name, must, c in caught:
        if not c:
            say(f"  MISSED: {name} (should fail {must})")
    ok = ok and bool(caught) and all(c for _, _, c in caught) and baseline
    result.update(controls_caught=sum(1 for _, _, c in caught if c), controls_total=len(caught), baseline_clean=baseline)

    say(f"\nPROMPTFOO GRADER: {'PASS' if ok else 'FAIL'}")
    result["gate"] = "PASS" if ok else "FAIL"

    if not a.no_audit:
        try:
            from claimsense_agent import audit

            tok = ((graded or {}).get("results", {}).get("stats", {}) or {}).get("tokenUsage", {}) or {}
            tokens = {"calls": 0, "failed_calls": 0, "input_tokens": tok.get("prompt", 0), "output_tokens": tok.get("completion", 0), "total_tokens": tok.get("total", 0)}
            audit.AuditLog().record({
                "source": "cli", "event": "evaluate", "operation": "run_promptfoo_evaluation", "status": "ok", "backend": "csv",
                "brain": "litellm" if a.judge else "mock", "args": {"judge": "litellm" if a.judge else "off"}, "result": result, "tokens": tokens,
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1), "actor": audit.actor("cli"),
            })
        except Exception as e:  # AuditError, or the package missing: report it, never swallow it
            print(f"\nAUDIT ERROR: {e}\nThe evaluation ran but could not be logged (CLAIMSENSE_AUDIT_LOG).")
            return 6
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
