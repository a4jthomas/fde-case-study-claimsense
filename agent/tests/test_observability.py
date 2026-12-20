"""The observability stack must not drift from the code: every metric and label a dashboard panel or a rule uses
has to be one the API or the agent exporter really exports, the committed dashboard has to match its builder, and the
compose profile has to keep its safe defaults."""
import atexit
import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
OBS = ROOT / "observability"
sys.path.insert(0, str(ROOT / "agent" / "src"))
sys.path.insert(0, str(ROOT / "platform" / "api"))

_DEFAULT_DIR = tempfile.TemporaryDirectory()
atexit.register(_DEFAULT_DIR.cleanup)
os.environ.setdefault("CLAIMSENSE_AUDIT_LOG", str(Path(_DEFAULT_DIR.name) / "default-audit.jsonl"))

from claimsense_agent import audit  # noqa: E402
from claimsense_agent import metrics_exporter as mx  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def exported():
    """{metric name: set of label names} for everything the API and the agent exporter export."""
    out = {}
    with tempfile.TemporaryDirectory() as d:
        srv = make_server(0, keys_path=Path(d) / "k.json", audit_path=None, state_path=Path(d) / "s.jsonl")
        try:
            for m in srv.metrics.registry._items:
                labels = set(m.labels)
                if m.__class__.__name__ == "Histogram":
                    for suffix in ("_bucket", "_sum", "_count"):
                        out[m.name + suffix] = labels | ({"le"} if suffix == "_bucket" else set())
                else:
                    out[m.name] = labels
        finally:
            srv.server_close()
    log_path = Path(_DEFAULT_DIR.name) / "one-record.jsonl"
    audit.AuditLog(log_path).record({"event": "triage", "source": "cli", "status": "ok", "operation": "record_triage_result",
                                     "duration_ms": 1.0, "result": {"queue": "AUTO_APPROVE", "coverage_verdict": "COVERED"}})
    am = mx.AuditMetrics(log_path)  # a populated log, because some gauges only appear once there is a record
    for s in vars(am).values():
        if isinstance(s, mx._Series):
            if s.kind == "histogram":
                for suffix in ("_bucket", "_sum", "_count"):
                    out[s.name + suffix] = set(s.labels) | ({"le"} if suffix == "_bucket" else set())
            else:
                out[s.name] = set(s.labels)
    # the exporter's plain gauges are written in render(); read their names from its output
    for line in am.render().splitlines():
        if line.startswith("# TYPE "):
            out.setdefault(line.split()[2], set())
    return out


def rule_exprs(text):
    """The ``expr:`` values in a Prometheus rules file (single line or a ``|`` block), without needing PyYAML."""
    exprs, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        m = re.match(r"^(\s*)(?:- )?expr:\s*(.*)$", lines[i])
        if m:
            indent, rest = len(m.group(1)), m.group(2).strip()
            if rest in ("|", ">"):
                block = []
                i += 1
                while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > indent):
                    block.append(lines[i].strip())
                    i += 1
                exprs.append(" ".join(b for b in block if b))
                continue
            exprs.append(rest)
        i += 1
    return exprs


def dashboard_exprs(dash):
    return [t["expr"] for p in dash["panels"] for t in p.get("targets", [])]


def check_expr(expr, known):
    """Return problems: unknown metrics, unknown labels, unbalanced brackets."""
    problems = []
    for open_, close in ("()", "[]", "{}"):
        if expr.count(open_) != expr.count(close):
            problems.append(f"unbalanced {open_}{close}")
    names = set(re.findall(r"\bclaimsense_[a-z0-9_]+", expr))
    for n in names:
        if n not in known:
            problems.append(f"unknown metric {n}")
    allowed = {"le", "job", "instance"}
    for n in names & set(known):
        allowed |= known[n]
    for sel in re.findall(r"\{([^{}]*)\}", expr):
        for label in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*(?:=~|!~|!=|=)", sel):
            if label not in allowed:
                problems.append(f"unknown label {label} in {{{sel}}}")
    for grp in re.findall(r"\bby\s*\(([^)]*)\)", expr):
        for label in (x.strip() for x in grp.split(",") if x.strip()):
            if label not in allowed:
                problems.append(f"unknown by-label {label}")
    return problems


class DashboardAndRulesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.known = exported()
        cls.dash = json.loads((OBS / "grafana" / "dashboards" / "claimsense.json").read_text(encoding="utf-8"))
        cls.rules = (OBS / "prometheus" / "rules.yml").read_text(encoding="utf-8")

    def test_the_committed_dashboard_matches_its_builder(self):
        builder = _load("build_dashboard", OBS / "build_dashboard.py")
        self.assertEqual(json.loads(json.dumps(builder.build())), self.dash, "run: python observability/build_dashboard.py")

    def test_every_panel_query_uses_real_metrics_and_labels(self):
        exprs = dashboard_exprs(self.dash)
        self.assertGreater(len(exprs), 30)
        for e in exprs:
            self.assertEqual(check_expr(e, self.known), [], e)

    def test_every_rule_and_alert_uses_real_metrics_and_labels(self):
        exprs = rule_exprs(self.rules)
        self.assertGreaterEqual(len(exprs), 10)
        for e in exprs:
            self.assertEqual(check_expr(e, self.known), [], e)

    def test_the_dashboard_is_well_formed(self):
        panels = [p for p in self.dash["panels"] if p["type"] != "row"]
        ids = [p["id"] for p in self.dash["panels"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(p["gridPos"]["x"] + p["gridPos"]["w"] <= 24 for p in panels))
        self.assertTrue(all(p.get("datasource", {}).get("uid") == "claimsense-prom" for p in panels if p["type"] != "text"))
        self.assertEqual(self.dash["uid"], "claimsense-ops")
        self.assertFalse(self.dash["editable"])

    def test_the_datasource_uid_matches_the_provisioned_one(self):
        ds = (OBS / "grafana" / "provisioning" / "datasources" / "prometheus.yml").read_text(encoding="utf-8")
        self.assertIn("uid: claimsense-prom", ds)
        self.assertIn("http://prometheus:9090", ds)

    def test_every_alert_has_a_severity_and_an_explanation(self):
        blocks = re.split(r"\n\s*- alert: ", self.rules)[1:]
        self.assertGreaterEqual(len(blocks), 8)
        for b in blocks:
            self.assertRegex(b, r"severity:\s*(critical|warning|info)", b[:60])
            self.assertIn("summary:", b)
            self.assertIn("description:", b)

    def test_the_slo_constants_match_the_alert_thresholds(self):
        builder = _load("build_dashboard", OBS / "build_dashboard.py")
        self.assertEqual((builder.SLO_AVAILABILITY, builder.SLO_LATENCY, builder.SLO_AGENT_SUCCESS), (0.995, 0.95, 0.99))
        self.assertIn("0.05", self.rules)  # the 5xx alert fires well before the 0.5% budget is the only thing left
        self.assertIn('le="0.5"', self.rules)  # the latency objective is "under 500 ms"


class PrometheusConfigTest(unittest.TestCase):
    def test_it_scrapes_the_api_with_a_key_file_and_the_agent_exporter(self):
        cfg = (OBS / "prometheus" / "prometheus.yml").read_text(encoding="utf-8")
        self.assertIn("metrics_path: /api/v1/metrics", cfg)
        self.assertIn("credentials_file: /run/secrets/prometheus.key", cfg)
        self.assertIn("api:3200", cfg)
        self.assertIn("agent-exporter:9108", cfg)
        self.assertNotIn("clmsn_", cfg)  # no key in the config


class ComposeProfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    def block(self, name):
        m = re.search(rf"^  {name}:\n(.*?)(?=^  \S|^\S|\Z)", self.text, re.M | re.S)
        self.assertIsNotNone(m, name)
        return m.group(1)

    def test_the_new_services_are_opt_in(self):
        for name in ("agent-exporter", "prometheus", "grafana"):
            self.assertIn('profiles: ["observability"]', self.block(name), name)
        for name in ("api", "web"):
            self.assertNotIn("profiles", self.block(name), name)

    def test_published_ports_are_local_only_and_the_exporter_publishes_none(self):
        for name in ("prometheus", "grafana"):
            for port in re.findall(r'- "([^"]+:\d+:\d+)"', self.block(name)):
                self.assertTrue(port.startswith("127.0.0.1:"), (name, port))
        self.assertNotIn("ports:", self.block("agent-exporter"))

    def test_images_are_pinned_and_secrets_come_from_files(self):
        for name in ("prometheus", "grafana"):
            image = re.search(r"image: (\S+)", self.block(name)).group(1)
            self.assertRegex(image, r":v?\d+\.\d+\.\d+$", image)
        self.assertIn("GF_SECURITY_ADMIN_PASSWORD__FILE", self.text)
        self.assertNotRegex(self.text, r"GF_SECURITY_ADMIN_PASSWORD:")
        self.assertNotIn("clmsn_", self.text)

    def test_the_audit_log_is_mounted_read_only(self):
        self.assertIn("./audit:/audit:ro", self.block("agent-exporter"))

    def test_secrets_are_git_ignored(self):
        self.assertIn("*", (OBS / "secrets" / ".gitignore").read_text(encoding="utf-8").split())


class SetupScriptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.setup = _load("obs_setup", OBS / "setup.py")

    def test_parse_key(self):
        out = "# keys are shown once\nCLAIMSENSE_API_KEY_PROMETHEUS=clmsn_abc-DEF_123   # observer\n"
        self.assertEqual(self.setup.parse_key(out), "clmsn_abc-DEF_123")
        with self.assertRaises(ValueError):
            self.setup.parse_key("nothing here")

    def test_the_grafana_password_is_created_once_and_never_printed(self):
        with tempfile.TemporaryDirectory() as d:
            path, created = self.setup.ensure_grafana_password(Path(d))
            first = path.read_text(encoding="utf-8")
            self.assertTrue(created)
            self.assertGreaterEqual(len(first.strip()), 20)
            path2, created2 = self.setup.ensure_grafana_password(Path(d))
            self.assertEqual((path2, created2, path2.read_text(encoding="utf-8")), (path, False, first))

    def test_mint_observer_key_asks_for_an_observer_role_and_reports_failure(self):
        calls = []

        def ok(cmd, **kw):
            calls.append(cmd)
            return mock.Mock(returncode=0, stdout="CLAIMSENSE_API_KEY_PROMETHEUS=clmsn_zzz   # observer\n", stderr="")

        self.assertEqual(self.setup.mint_observer_key(ok), "clmsn_zzz")
        self.assertIn("observer", calls[0])
        self.assertIn("prometheus", calls[0])

        def bad(cmd, **kw):
            return mock.Mock(returncode=1, stdout="", stderr="service api is not running")

        with self.assertRaises(RuntimeError) as cm:
            self.setup.mint_observer_key(bad)
        self.assertIn("docker compose up", str(cm.exception))

    def test_main_does_not_print_secrets(self):
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.setup, "SECRETS", Path(d)), \
                mock.patch.object(self.setup, "ROOT", Path(d).parent), \
                mock.patch.object(self.setup, "mint_observer_key", return_value="clmsn_SECRETKEYVALUE"), \
                mock.patch.object(self.setup.subprocess, "run", return_value=mock.Mock(returncode=0)):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = self.setup.main(["--no-restart"])
            self.assertEqual(rc, 0)
            self.assertNotIn("SECRETKEYVALUE", buf.getvalue())
            key = (Path(d) / "prometheus" / "prometheus.key").read_text(encoding="utf-8").strip()
            self.assertEqual(key, "clmsn_SECRETKEYVALUE")
            pw = (Path(d) / "grafana" / "admin-password").read_text(encoding="utf-8").strip()
            self.assertNotIn(pw, buf.getvalue())


if __name__ == "__main__":
    unittest.main()
