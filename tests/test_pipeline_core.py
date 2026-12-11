"""Tests for ccr.pipeline: gates, synthesis, rendering, scoring."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from ccr import manifest as manifest_mod  # noqa: E402
from ccr import pipeline  # noqa: E402

GOOD = "[app.py:1] \u2014 hardcoded key in source \u2192 any reader gets the key"


def _manifest():
    return manifest_mod.load()


def _results():
    return {
        "security": {"findings": [
            {"finding": GOOD, "severity": "CRITICAL", "est_hours": 2,
             "da_verdict": "CONFIRMED", "tags": ["CWE-798"]},
        ]},
        "code_quality": {"findings": [
            {"finding": "[b.py:2] \u2014 flaw \u2192 failure", "severity": "HIGH",
             "est_hours": 5, "da_verdict": "CONFIRMED", "tags": ["dead-code"]},
        ]},
    }


class TestCompletion(unittest.TestCase):
    """Agent coverage thresholds."""

    @classmethod
    def setUpClass(cls):
        cls.manifest = _manifest()

    def test_full_threshold_pass(self):
        ratio = pipeline.check_completion(
            self.manifest, "max", ["a", "b", "c", "d"], ["a", "b", "c"]
        )
        self.assertAlmostEqual(ratio, 0.75)

    def test_full_threshold_fail(self):
        with self.assertRaises(RuntimeError) as ctx:
            pipeline.check_completion(
                self.manifest, "max", ["a", "b", "c", "d"], ["a", "b"]
            )
        self.assertIn("insufficient", str(ctx.exception))

    def test_quick_threshold_pass(self):
        ratio = pipeline.check_completion(
            self.manifest, "min", ["a", "b", "c"], ["a", "b"]
        )
        self.assertAlmostEqual(ratio, 2 / 3)

    def test_quick_threshold_fail(self):
        with self.assertRaises(RuntimeError):
            pipeline.check_completion(
                self.manifest, "min", ["a", "b", "c"], ["a"]
            )

    def test_duplicate_ids_do_not_inflate(self):
        with self.assertRaises(RuntimeError):
            pipeline.check_completion(
                self.manifest, "max", ["a", "a", "b", "c"], ["a", "a"]
            )

    def test_empty_plan(self):
        self.assertEqual(
            pipeline.check_completion(self.manifest, "max", [], []), 0.0
        )

    def test_gate_and_state_share_one_ratio_rule(self):
        # The state file and the synthesis gate answer the same question with
        # the same dedupe-and-filter rule. Pinning them to one number keeps a
        # change to either side from drifting the other.
        from ccr import state as state_mod

        planned = ["security", "security", "architecture", "testing", "docs"]
        completed = ["security", "security", "architecture", "testing", "ghost"]
        ratio = pipeline.check_completion(
            self.manifest, "max", planned, completed
        )
        self.assertAlmostEqual(ratio, 0.75)
        self.assertAlmostEqual(state_mod.completed_ratio(planned, completed), ratio)


class TestSynthesize(unittest.TestCase):
    """Model assembly."""

    def test_manifest_settings_are_applied_per_call(self):
        # Agent identity and calibration are module-level in the findings
        # engine, and each load overwrites them. A report must follow the
        # manifest it was handed, not whichever one was loaded last.
        from ccr import findings as findings_mod

        saved = {
            "overlap_threshold": findings_mod.OVERLAP_THRESHOLD,
            "large_fix_hours": findings_mod.LARGE_FIX_HOURS,
            "quick_win_cap_hours": findings_mod.QUICK_WIN_CAP_HOURS,
        }
        self.addCleanup(findings_mod.set_calibration, saved)
        manifest_a = copy.deepcopy(_manifest())
        manifest_a.setdefault("calibration", {})["quick_win_cap_hours"] = 0.5
        # What a later load leaves live must not decide A's roadmap.
        findings_mod.set_calibration({"quick_win_cap_hours": 10.0})
        results = {"code_quality": {"findings": [{
            "finding": "[b.py:2] \u2014 flaw \u2192 failure",
            "severity": "MEDIUM", "est_hours": 2,
            "da_verdict": "CONFIRMED",
        }]}}
        model = pipeline.synthesize(manifest_a, results, ["code_quality"])
        # A 2h quick win is beyond A's 0.5h cap, so it belongs to phase 2.
        self.assertEqual(model["roadmap"][1], [])
        self.assertEqual(len(model["roadmap"][2]), 1)

    def test_ingest_results_applies_the_manifest_it_was_handed(self):
        # ingest_results is the stage synthesize and validate-results share,
        # and callers may use it directly. The settings it reviews findings
        # under must come from its own manifest argument, not from whichever
        # manifest was applied to this thread last.
        from ccr import findings as findings_mod

        saved = {
            "overlap_threshold": findings_mod.OVERLAP_THRESHOLD,
            "large_fix_hours": findings_mod.LARGE_FIX_HOURS,
            "quick_win_cap_hours": findings_mod.QUICK_WIN_CAP_HOURS,
        }
        self.addCleanup(findings_mod.set_calibration, saved)
        manifest_a = copy.deepcopy(_manifest())
        manifest_a.setdefault("calibration", {})["overlap_threshold"] = 0.11
        findings_mod.set_calibration({"overlap_threshold": 0.99})
        results = {"code_quality": {"findings": [{
            "finding": "[b.py:2] \u2014 flaw \u2192 failure",
            "severity": "MEDIUM", "est_hours": 2,
            "da_verdict": "CONFIRMED",
        }]}}
        pipeline.ingest_results(manifest_a, results, ["code_quality"])
        self.assertEqual(findings_mod.OVERLAP_THRESHOLD, 0.11)

    def test_domains_come_from_manifest(self):
        model = pipeline.synthesize(
            _manifest(), _results(), ["security", "code_quality"]
        )
        domains = {item["domain"] for item in model["findings"]}
        self.assertEqual(domains, {"Security", "Code Quality"})

    def test_ids_assigned(self):
        model = pipeline.synthesize(
            _manifest(), _results(), ["security", "code_quality"]
        )
        self.assertEqual(
            [item["id"] for item in model["findings"]], ["F-001", "F-002"]
        )

    def test_skips_missing_agents(self):
        model = pipeline.synthesize(
            _manifest(), _results(), ["security", "code_quality", "devops"]
        )
        self.assertEqual(model["agent_status"]["total"], 3)
        self.assertEqual(model["agent_status"]["completed"], 2)

    def test_plan_order_controls_finding_order(self):
        model = pipeline.synthesize(
            _manifest(), _results(), ["code_quality", "security"]
        )
        self.assertEqual(model["findings"][0]["domain"], "Code Quality")

    def test_rejected_kept_separate(self):
        results = {"security": {"findings": [
            {"finding": "no anchor", "severity": "HIGH", "da_verdict": "CONFIRMED"},
        ]}}
        model = pipeline.synthesize(_manifest(), results, ["security"])
        self.assertEqual(model["findings"], [])
        self.assertEqual(len(model["rejected"]), 1)

    def test_baseline_re_review_count_defaults_to_zero(self):
        model = pipeline.synthesize(_manifest(), _results(), ["security"])
        self.assertEqual(model["baseline"]["re_review_count"], 0)

    def test_baseline_carries_re_review_count(self):
        model = pipeline.synthesize(
            _manifest(), _results(), ["security"], re_review_count=2
        )
        self.assertEqual(model["baseline"]["re_review_count"], 2)


class TestRenderAndWrite(unittest.TestCase):
    """Output rendering and file writing."""

    def test_unknown_format_raises(self):
        model = pipeline.synthesize(_manifest(), _results(), ["security"])
        with self.assertRaises(ValueError):
            pipeline.render(model, "xml")

    def test_render_both(self):
        model = pipeline.synthesize(_manifest(), _results(), ["security"])
        output = pipeline.render(model, "both")
        self.assertEqual(set(output), {"markdown", "json"})

    def test_write_outputs(self):
        model = pipeline.synthesize(_manifest(), _results(), ["security"])
        with tempfile.TemporaryDirectory() as tmp:
            paths = pipeline.write_outputs(model, Path(tmp) / "report", "both")
            self.assertEqual(len(paths), 2)
            for path in paths:
                self.assertTrue(path.exists())
            payload = json.loads(
                (Path(tmp) / "report.json").read_text(encoding="utf-8")
            )
            self.assertIn("report", payload)


class TestEvaluate(unittest.TestCase):
    """Coverage scoring."""

    def _model(self, results=None):
        return pipeline.synthesize(
            _manifest(),
            _results() if results is None else results,
            ["security", "code_quality"],
        )

    def test_full_coverage(self):
        score = pipeline.evaluate(self._model(), ["CWE-798", "dead-code"])
        self.assertEqual(score["matched"], 2)
        self.assertEqual(score["coverage"], 1.0)
        self.assertEqual(score["missing"], [])

    def test_missing_issue(self):
        score = pipeline.evaluate(self._model(), ["CWE-798", "n-plus-one-query"])
        self.assertEqual(score["missing"], ["n-plus-one-query"])
        self.assertAlmostEqual(score["coverage"], 0.5)

    def test_empty_expected(self):
        score = pipeline.evaluate(self._model(), [])
        self.assertEqual(score["coverage"], 1.0)

    def test_no_findings(self):
        model = pipeline.synthesize(_manifest(), {}, [])
        score = pipeline.evaluate(model, ["x"])
        self.assertEqual(score["precision"], 0.0)
        self.assertEqual(score["coverage"], 0.0)


class TestMalformedResultGuard(unittest.TestCase):
    def _malformed(self, count, finding="no anchor here"):
        return {"security": {"findings": [
            {"finding": finding, "severity": "MEDIUM", "est_hours": 1}
            for _ in range(count)
        ]}}

    def test_many_missing_anchors_raise(self):
        with self.assertRaises(ValueError) as ctx:
            pipeline.synthesize(
                _manifest(), self._malformed(5), ["security"],
            )
        self.assertIn("malformed", str(ctx.exception))

    def test_blank_findings_raise(self):
        with self.assertRaises(ValueError) as ctx:
            pipeline.synthesize(
                _manifest(), self._malformed(5, finding="   "), ["security"],
            )
        self.assertIn("malformed", str(ctx.exception))

    def test_small_malformed_set_is_tolerated(self):
        model = pipeline.synthesize(
            _manifest(), self._malformed(3), ["security"],
        )
        self.assertEqual(model["findings"], [])

    def test_weasel_findings_are_demoted_not_malformed(self):
        results = {"security": {"findings": [
            {"finding": "[a.py:1] \u2014 flaw \u2192 failure might occur",
             "severity": "LOW", "est_hours": 1}
            for _ in range(5)
        ]}}
        model = pipeline.synthesize(_manifest(), results, ["security"])
        self.assertEqual(len(model["findings"]), 1)
        self.assertEqual(model["findings"][0]["da_verdict"], "QUESTIONABLE")
        self.assertEqual(
            model["findings"][0]["weasel_word"], "weasel word: might"
        )
        self.assertEqual(model["rejected"], [])


class TestBaselineDomainIds(unittest.TestCase):
    def test_baseline_uses_canonical_ids(self):
        model = pipeline.synthesize(
            _manifest(), _results(), ["security", "code_quality"],
        )
        keys = set(model["baseline"]["per_domain_open_findings"])
        self.assertIn("security", keys)
        self.assertIn("code_quality", keys)
        self.assertNotIn("Security", keys)

    def test_id_colliding_with_another_report_name_stays_distinct(self):
        # The architecture agent's label is also the security agent's id. The
        # baseline is keyed by id, so "security" must not be remapped onto
        # "architecture" and lose one score.
        manifest = _manifest()
        for agent in manifest["agents"]:
            if agent["id"] == "architecture":
                agent["report"] = "security"
        results = {
            "security": {"findings": [
                {"finding": GOOD, "severity": "CRITICAL", "est_hours": 2,
                 "da_verdict": "CONFIRMED"},
            ]},
            "architecture": {"findings": [
                {"finding": "[c.py:3] \u2014 circular import between modules "
                            "\u2192 startup deadlock",
                 "severity": "LOW", "est_hours": 8,
                 "da_verdict": "CONFIRMED"},
            ]},
        }
        model = pipeline.synthesize(
            manifest, results, ["security", "architecture"],
        )
        scores = model["baseline"]["per_domain_scores"]
        open_findings = model["baseline"]["per_domain_open_findings"]
        self.assertEqual(set(scores), {"security", "architecture"})
        self.assertEqual(set(open_findings), {"security", "architecture"})
        self.assertEqual(open_findings["security"], {"critical": 1, "high": 0})
        self.assertEqual(
            open_findings["architecture"], {"critical": 0, "high": 0},
        )
        self.assertEqual(scores["security"], 8.0)


if __name__ == "__main__":
    unittest.main()
