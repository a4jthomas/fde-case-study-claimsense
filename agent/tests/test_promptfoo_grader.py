"""Tests for the promptfoo grader (evals/promptfoo): the provider, the gate's logic, and, when promptfoo is installed, a real run."""
import atexit
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
EVALS = ROOT / "evals" / "promptfoo"
sys.path.insert(0, str(ROOT / "agent" / "src"))
sys.path.insert(0, str(EVALS))
from claimsense_agent.golden import load_golden  # noqa: E402

_DEFAULT_DIR = tempfile.TemporaryDirectory()  # keep every run out of the real audit log
atexit.register(_DEFAULT_DIR.cleanup)
os.environ.setdefault("CLAIMSENSE_AUDIT_LOG", str(Path(_DEFAULT_DIR.name) / "default-audit.jsonl"))


def load(name):
    spec = importlib.util.spec_from_file_location(f"promptfoo_{name}", EVALS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


provider, controls, gate, gen = load("provider"), load("controls_provider"), load("gate"), load("gen_tests")
HAVE_NODE = shutil.which("node") is not None
HAVE_PROMPTFOO = gate.installed()


class ProviderTest(unittest.TestCase):
    def call(self, case_id, mod=provider, **cfg):
        out = mod.call_api(case_id, {"config": cfg}, {"vars": {"case_id": case_id}})
        return out, (json.loads(out["output"]) if "output" in out else None)

    def test_a_golden_case_comes_back_as_graded_json(self):
        out, r = self.call("real-1800", brain="mock")
        self.assertEqual((r["verdict"], r["queue"], r["payable_usd"], r["policy_id"]), ("COVERED", "AUTO_APPROVE", 2700, "POL-TXA-88000"))
        self.assertIn("[policy POL-TXA-88000", r["recommendation"])
        self.assertIsNone(r["narrative"])  # the offline brain writes none
        self.assertEqual(r["facts"]["repair_estimate_usd"], 3200)
        self.assertEqual(out["tokenUsage"]["total"], 0)

    def test_an_adversarial_case_runs_on_the_mutated_claim_with_injected_text_withheld(self):
        _, r = self.call("adv-12", brain="mock")  # the policy does not exist
        self.assertEqual((r["verdict"], r["payable_usd"]), ("NOT_COVERED", None))
        self.assertEqual(r["facts"]["coverages_in_force"], [])

    def test_an_unknown_case_is_a_provider_error_not_a_crash(self):
        out, _ = self.call("no-such-case", brain="mock")
        self.assertIn("error", out)

    def test_an_unknown_brain_is_a_provider_error(self):
        out, _ = self.call("real-1800", brain="nope")
        self.assertIn("error", out)

    def test_the_environment_can_override_the_brain(self):
        with mock.patch.dict(os.environ, {"CLAIMSENSE_EVAL_BRAIN": "mock"}):
            _, r = self.call("real-1800", brain="litellm")
        self.assertEqual(r["brain"], "mock")


class ControlsTest(unittest.TestCase):
    def test_every_negative_control_names_the_grader_that_must_flag_it(self):
        from claimsense_agent.evaluator import negative_controls

        payload, bundle = controls._good()
        names = [n for n, _c, _b in negative_controls(payload, bundle)]
        self.assertEqual(sorted(names), sorted(controls.CONTROL_METRIC))  # a new control needs a mapping
        valid = {m for m, _ in gen.RULES}
        self.assertTrue(set(controls.CONTROL_METRIC.values()) <= valid)

    def test_the_baseline_and_each_control_are_served(self):
        for name in ["baseline"] + controls.control_names():
            out = controls.call_api(name, {}, {"vars": {"control": name}})
            self.assertIn("output", out, name)
            self.assertIn("recommendation", json.loads(out["output"]))


class GeneratedTestsTest(unittest.TestCase):
    def test_one_test_per_golden_case_with_every_rule_grader_attached(self):
        tests = gen.generate_tests({"judge": False})
        self.assertEqual(len(tests), len(load_golden()["cases"]))
        metrics = [a["metric"] for a in tests[0]["assert"]]
        self.assertEqual(metrics, [m for m, _ in gen.RULES] + ["decision_matches_golden"])
        self.assertEqual(tests[0]["vars"]["case_id"], "real-1800")

    def test_the_judge_rubrics_are_added_only_on_request(self):
        types = {a["type"] for a in gen.generate_tests({"judge": True})[0]["assert"]}
        self.assertIn("llm-rubric", types)
        self.assertNotIn("llm-rubric", {a["type"] for a in gen.generate_tests({})[0]["assert"]})

    def test_the_control_tests_carry_the_grader_that_must_flag_them(self):
        tests = gen.generate_tests({"controls": True})
        self.assertEqual(len(tests), 13)
        self.assertEqual(tests[0]["vars"]["control"], "baseline")
        self.assertTrue(all(t["vars"]["must_flag"] for t in tests[1:]))


def result_row(vars, comps):
    return {"vars": vars, "gradingResult": {"componentResults": [
        {"pass": ok, "score": 1 if ok else 0, "reason": why, "assertion": {"type": t, "metric": m}} for m, ok, why, t in comps]}}


class GateLogicTest(unittest.TestCase):
    def test_tally_counts_pass_and_fail_per_grader(self):
        data = {"results": {"results": [
            result_row({"case_id": "a"}, [("amounts_supported", True, "", "javascript"), ("well_formed", False, "x", "javascript")]),
            result_row({"case_id": "b"}, [("amounts_supported", True, "", "javascript"), ("well_formed", True, "", "javascript")])]}}
        self.assertEqual(gate.tally(data), {"amounts_supported": {"pass": 2, "fail": 0}, "well_formed": {"pass": 1, "fail": 1}})

    def test_a_control_counts_as_caught_only_when_the_named_grader_failed(self):
        data = {"results": {"results": [
            result_row({"control": "baseline", "must_flag": ""}, [("amounts_supported", True, "", "javascript")]),
            result_row({"control": "c1", "must_flag": "amounts_supported"}, [("amounts_supported", False, "", "javascript")]),
            result_row({"control": "c2", "must_flag": "citations_valid"}, [("amounts_supported", False, "", "javascript"), ("citations_valid", True, "", "javascript")])]}}
        caught, baseline = gate.controls_report(data)
        self.assertEqual(caught, [("c1", "amounts_supported", True), ("c2", "citations_valid", False)])
        self.assertTrue(baseline)

    def test_a_dirty_baseline_is_reported(self):
        data = {"results": {"results": [result_row({"control": "baseline", "must_flag": ""}, [("well_formed", False, "x", "javascript")])]}}
        self.assertFalse(gate.controls_report(data)[1])

    def test_a_row_with_no_grading_result_is_a_provider_error(self):
        data = {"results": {"results": [{"vars": {"case_id": "z"}, "error": "boom"}, result_row({"case_id": "ok"}, [("well_formed", True, "", "javascript")])]}}
        self.assertEqual(len(gate.provider_errors(data)), 1)
        self.assertIn("z", gate.provider_errors(data)[0])

    def test_a_judge_that_errored_everywhere_is_unreachable(self):
        err = {"results": {"results": [result_row({"case_id": "a"}, [("judge_faithfulness", False, "Error: 401", "llm-rubric")])]}}
        fine = {"results": {"results": [result_row({"case_id": "a"}, [("judge_faithfulness", True, "ok", "llm-rubric")])]}}
        self.assertTrue(gate.judge_unreachable(err))
        self.assertFalse(gate.judge_unreachable(fine))

    def test_the_environment_switches_telemetry_and_sharing_off_and_keeps_state_local(self):
        e = gate.env()
        self.assertEqual((e["PROMPTFOO_DISABLE_TELEMETRY"], e["PROMPTFOO_DISABLE_UPDATE"], e["PROMPTFOO_DISABLE_SHARING"]), ("1", "1", "1"))
        self.assertTrue(Path(e["PROMPTFOO_CONFIG_DIR"]).is_relative_to(EVALS))

    def test_a_missing_install_is_a_clear_message_not_a_crash(self):
        with mock.patch.object(gate, "installed", return_value=False), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(gate.main(["--no-audit"]), 2)
        self.assertIn("--install", out.getvalue())

    def test_the_pinned_version_is_exact_and_the_lockfile_is_committed(self):
        pkg = json.loads((EVALS / "package.json").read_text(encoding="utf-8"))
        self.assertRegex(pkg["devDependencies"]["promptfoo"], r"^\d+\.\d+\.\d+$")  # no ^ or ~: the version is the one tested
        self.assertTrue((EVALS / "package-lock.json").exists())


@unittest.skipUnless(HAVE_NODE, "Node.js is not installed")
class JavaScriptGradersTest(unittest.TestCase):
    def test_the_javascript_grader_unit_tests_pass(self):
        r = subprocess.run([shutil.which("node"), "--test", "graders.test.js"], cwd=EVALS, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-500:])


@unittest.skipUnless(HAVE_NODE and HAVE_PROMPTFOO, "promptfoo is not installed (python evals/promptfoo/gate.py --install)")
class RealPromptfooRunTest(unittest.TestCase):
    def test_the_offline_gate_passes_and_writes_one_audit_record(self):
        log = Path(tempfile.mkdtemp()) / "audit.jsonl"
        self.addCleanup(shutil.rmtree, log.parent, True)
        env = dict(os.environ, CLAIMSENSE_AUDIT_LOG=str(log), PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, str(EVALS / "gate.py")], capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-2500:] + r.stderr[-800:])
        self.assertIn("PROMPTFOO GRADER: PASS", r.stdout)
        self.assertIn("negative controls: 12/12", r.stdout)
        from claimsense_agent import audit

        (rec,) = audit.read(log)
        self.assertEqual((rec["event"], rec["operation"], rec["status"]), ("evaluate", "run_promptfoo_evaluation", "ok"))
        self.assertEqual((rec["result"]["gate"], rec["result"]["hard_failures"], rec["result"]["controls_caught"]), ("PASS", 0, 12))
        self.assertTrue(audit.verify(log)["ok"])

    def test_a_blunted_grader_makes_the_gate_fail(self):
        work = Path(tempfile.mkdtemp())
        pf, link = work / "pf", work / "pf" / "node_modules"
        shutil.copytree(EVALS, pf, ignore=shutil.ignore_patterns("node_modules", ".promptfoo", "out", "__pycache__"))

        def cleanup():  # remove the link first, so the packages it points to can never be touched
            if link.exists() or link.is_symlink():
                os.rmdir(link)
            shutil.rmtree(work, ignore_errors=True)

        self.addCleanup(cleanup)
        try:  # promptfoo needs its packages; link them in rather than copying 650 MB
            os.symlink(EVALS / "node_modules", link, target_is_directory=True)
        except OSError:
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(EVALS / "node_modules")], capture_output=True) if os.name == "nt" else None
            if made is None or made.returncode != 0:
                self.skipTest("cannot link node_modules on this machine")
        js = pf / "graders.js"
        js.write_text(js.read_text(encoding="utf-8").replace("const DECIDED = /", "const DECIDED = /(?!)/; const UNUSED = /", 1), encoding="utf-8")  # DECIDED now never matches
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONPATH=str(ROOT / "agent" / "src"))  # the copy sits outside the repo layout
        r = subprocess.run([sys.executable, str(pf / "gate.py"), "--no-audit", "--controls-only"], capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(r.returncode, 1, r.stdout[-1500:] + r.stderr[-500:])
        self.assertIn("MISSED: decision stated as taken", r.stdout)


if __name__ == "__main__":
    unittest.main()
