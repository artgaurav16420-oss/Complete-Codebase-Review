"""Tests for ccr.manifest: loading, validation, and helpers."""

import copy
import importlib
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from ccr import manifest as manifest_mod

ROOT = Path(__file__).resolve().parent.parent


class TestManifestLoad(unittest.TestCase):
    """Manifest loads and validates."""

    @classmethod
    def setUpClass(cls):
        cls.manifest = manifest_mod.load()

    def test_has_fourteen_agents(self):
        self.assertEqual(len(self.manifest["agents"]), 14)

    def test_has_twelve_env_vars(self):
        self.assertEqual(len(self.manifest["env_vars"]), 12)

    def test_agent_ids_helper(self):
        ids = manifest_mod.agent_ids(self.manifest)
        self.assertIn("security", ids)
        self.assertIn("process_quality", ids)

    def test_report_name(self):
        self.assertEqual(
            manifest_mod.report_name(self.manifest, "code_quality"),
            "Code Quality",
        )

    def test_env_var_names(self):
        dummy_manifest = {
            "env_vars": [
                {"name": "CODE_REVIEW_EFFORT"},
                {"name": "CODE_REVIEW_TIMEOUT_SEC"}
            ]
        }
        names = manifest_mod.env_var_names(dummy_manifest)
        self.assertEqual(names, ["CODE_REVIEW_EFFORT", "CODE_REVIEW_TIMEOUT_SEC"])

    def test_unknown_agent_raises(self):
        with self.assertRaises(ValueError):
            manifest_mod.report_name(self.manifest, "nope")

    def test_floor_for_known_and_unknown(self):
        self.assertEqual(
            manifest_mod.floor_for(self.manifest, "circular_dependency"), 8.0
        )
        self.assertEqual(manifest_mod.floor_for(self.manifest, "other"), 1.0)

    def test_load_pushes_calibration_into_findings(self):
        from ccr import findings as findings_mod
        calibration = self.manifest["calibration"]
        self.assertEqual(findings_mod.OVERLAP_THRESHOLD,
                         calibration["overlap_threshold"])
        self.assertEqual(findings_mod.LARGE_FIX_HOURS,
                         calibration["large_fix_hours"])
        self.assertEqual(findings_mod.QUICK_WIN_CAP_HOURS,
                         calibration["quick_win_cap_hours"])

    def test_loading_the_manifest_does_not_import_renderer_or_providers(self):
        # The loader validates the manifest and pushes its settings into the
        # finding engine. It used to import the renderer and the providers
        # too, dragging the whole package into every caller that only wanted
        # the manifest. The enforced value sets live in ccr.constants now.
        code = (
            "import sys, ccr.manifest as m\n"
            "m.load()\n"
            "print(int('ccr.report' in sys.modules),"
            " int('ccr.providers' in sys.modules))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=str(ROOT),
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "0 0")

    def test_version_matches_pyproject(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        version = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text).group(1)
        self.assertEqual(self.manifest["version"], version)

    def test_version_matches_skill_frontmatter(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        version = re.search(r"(?m)^version:\s*(\S+)", text).group(1)
        self.assertEqual(self.manifest["version"], version)


class TestPackageImport(unittest.TestCase):
    """Importing the package must not read or apply the manifest."""

    def test_import_does_not_load_the_manifest(self):
        # ccr/__init__ used to load pipeline.json at import time, and that
        # load pushed the calibration into the findings engine's thread-local
        # settings, so importing any leaf module reconfigured the engine.
        import ccr

        with mock.patch.object(
                manifest_mod, "load",
                side_effect=AssertionError("manifest loaded at import")):
            importlib.reload(ccr)
        self.assertTrue(ccr.__version__)

    def test_version_is_the_generated_literal(self):
        # One version source: the literal tools/generate.py writes, not a
        # second answer derived from the manifest file.
        import ccr
        from ccr import _version

        self.assertEqual(ccr.__version__, _version.__version__)


class TestManifestValidation(unittest.TestCase):
    """Invalid manifests are rejected with ValueError."""

    @classmethod
    def setUpClass(cls):
        with open(ROOT / "ccr" / "pipeline.json", encoding="utf-8") as f:
            cls.base = json.load(f)

    def _broken(self):
        return copy.deepcopy(self.base)

    def test_missing_key(self):
        data = self._broken()
        del data["thresholds"]
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_duplicate_agent(self):
        data = self._broken()
        data["agents"].append(dict(data["agents"][0]))
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_non_string_agent_alias(self):
        data = self._broken()
        data["agents"][0]["report"] = 7
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("must be a string", str(ctx.exception))

    def test_agent_id_may_not_use_the_result_file_prefix(self):
        # A result is phase_<id>.json. An agent called phase_security would
        # name its fixture exactly as the canonical result of agent security.
        data = self._broken()
        data["agents"][0]["id"] = "phase_security"
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("reserved prefix", str(ctx.exception))

    def test_agent_id_may_not_be_empty(self):
        # A result is phase_<id>.json, so an empty id names phase_.json and
        # discovery strips the prefix back to nothing: the planned result
        # could never be found.
        data = self._broken()
        data["agents"][0]["id"] = ""
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("must not be empty", str(ctx.exception))

    def test_agent_id_may_not_contain_a_path_separator(self):
        # A result is phase_<id>.json in the cache root, and the cache scan
        # lists the root only. An id with a separator names a file in a
        # subdirectory the scan never sees, so the agent's result could
        # never be found, and a ".." could name a file outside the cache.
        for agent_id in ("team/security", "team\\security", "../escape"):
            data = self._broken()
            old = data["agents"][0]["id"]
            data["agents"][0]["id"] = agent_id
            # Every other reference follows the renamed agent, so the id
            # rule is the only thing left to fail.
            data["base_agents"] = [
                agent_id if item == old else item
                for item in data["base_agents"]
            ]
            data["thresholds"]["quick_agents"] = [
                agent_id if item == old else item
                for item in data["thresholds"]["quick_agents"]
            ]
            with self.assertRaises(ValueError) as ctx:
                manifest_mod.validate(data)
            self.assertIn("valid file name", str(ctx.exception))

    def test_agent_id_may_not_contain_a_character_windows_rejects(self):
        # The prompt and the result are file names, and Windows rejects
        # these characters in one. An id carrying one passes validation on
        # Linux and fails when record writes the prompt on Windows.
        for agent_id in ("why?", "a:b", "star*", "pipe|", "quote\""):
            data = self._broken()
            old = data["agents"][0]["id"]
            data["agents"][0]["id"] = agent_id
            data["base_agents"] = [
                agent_id if item == old else item
                for item in data["base_agents"]
            ]
            data["thresholds"]["quick_agents"] = [
                agent_id if item == old else item
                for item in data["thresholds"]["quick_agents"]
            ]
            with self.assertRaises(ValueError) as ctx:
                manifest_mod.validate(data)
            self.assertIn("valid file name", str(ctx.exception))

    def test_explicit_null_security_agent_is_rejected(self):
        # A null id says "no agent", not "the default": it would point the
        # HIGH-finding check at an id the manifest may no longer declare.
        data = self._broken()
        data["security_agent_id"] = None
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("not null", str(ctx.exception))

    def test_absent_security_agent_is_accepted(self):
        # Older manifests have no field at all; that keeps the default.
        data = self._broken()
        del data["security_agent_id"]
        manifest_mod.validate(data)

    def test_duplicate_env_var(self):
        data = self._broken()
        data["env_vars"].append(dict(data["env_vars"][0]))
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_duplicate_env_var_key(self):
        # Two entries with distinct names but one key collapse into one
        # environment variable at generation time, so the name-uniqueness
        # check alone lets the manifest through with a key it cannot map.
        data = self._broken()
        second = dict(data["env_vars"][1])
        second["name"] = "CCR_TEST_OTHER"
        data["env_vars"].append(second)
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("duplicate env var key", str(ctx.exception))

    def test_non_string_env_var_key(self):
        data = self._broken()
        # CODE_REVIEW_TIMEOUT_SEC is the entry that carries a key.
        data["env_vars"][1]["key"] = 7
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("not a string", str(ctx.exception))

    def test_non_string_env_var_field(self):
        # The timeout reader passes this name to os.environ.get, which
        # raises TypeError on a non-string key. The manifest load must
        # reject it instead of planning dying later.
        data = self._broken()
        data["env_vars"][0]["name"] = 123
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("not a string", str(ctx.exception))

    def test_empty_env_var_name(self):
        data = self._broken()
        data["env_vars"][0]["name"] = ""
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("name is empty", str(ctx.exception))

    def test_threshold_out_of_range(self):
        data = self._broken()
        data["thresholds"]["full_completion"] = 1.5
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_thresholds_must_be_an_object(self):
        for bad in (None, [], "x", 3):
            data = self._broken()
            data["thresholds"] = bad
            with self.subTest(thresholds=bad):
                with self.assertRaises(ValueError):
                    manifest_mod.validate(data)

    def test_quick_timeout_must_be_a_positive_whole_number(self):
        # _timeout_sec reads thresholds.quick_timeout_sec in Quick Mode. A
        # missing key, a non-number, a non-whole number or a non-positive
        # value used to reach int() unchecked: KeyError/TypeError past the
        # CLI handler, or a negative timeout printed in the plan.
        for bad in ("abc", None, -5, 0, [30], True, 1.5, 10 ** 400):
            data = self._broken()
            data["thresholds"]["quick_timeout_sec"] = bad
            with self.subTest(quick_timeout_sec=bad):
                with self.assertRaises(ValueError):
                    manifest_mod.validate(data)
        data = self._broken()
        del data["thresholds"]["quick_timeout_sec"]
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_tech_debt_floor_must_be_a_finite_non_negative_number(self):
        # review_findings applies float(floor) to these values. A negative
        # or infinite floor used to flow straight into est_hours, and a
        # non-number crashed synthesize instead of failing the load.
        for bad in (-2, "abc", [8], None, True, float("inf"), 10 ** 400):
            data = self._broken()
            data["tech_debt_floors"]["circular_dependency"] = bad
            with self.subTest(floor=bad):
                with self.assertRaises(ValueError) as ctx:
                    manifest_mod.validate(data)
                self.assertIn("tech_debt_floors", str(ctx.exception))

    def test_calibration_out_of_range(self):
        data = self._broken()
        data["calibration"]["overlap_threshold"] = 1.5
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_calibration_unknown_key(self):
        data = self._broken()
        data["calibration"]["ghost"] = 1.0
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("unknown key", str(ctx.exception))

    def test_calibration_bool_rejected(self):
        data = self._broken()
        data["calibration"]["large_fix_hours"] = True
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_calibration_overflowing_int_rejected(self):
        data = self._broken()
        data["calibration"]["large_fix_hours"] = 10 ** 400
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("out of range", str(ctx.exception))

    def test_calibration_is_optional(self):
        data = self._broken()
        del data["calibration"]
        manifest_mod.validate(data)

    def test_tech_debt_label_missing(self):
        data = self._broken()
        del data["tech_debt_labels"]["circular_dependency"]
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("missing", str(ctx.exception))

    def test_tech_debt_label_for_unknown_floor(self):
        data = self._broken()
        data["tech_debt_labels"]["ghost"] = "Ghost"
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        self.assertIn("unknown floor", str(ctx.exception))

    def test_tech_debt_labels_must_be_object(self):
        data = self._broken()
        data["tech_debt_labels"] = []
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_tech_debt_labels_are_optional(self):
        data = self._broken()
        del data["tech_debt_labels"]
        manifest_mod.validate(data)

    def test_quick_agent_unknown(self):
        data = self._broken()
        data["thresholds"]["quick_agents"].append("ghost")
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_missing_agent_field(self):
        data = self._broken()
        del data["agents"][0]["coverage"]
        with self.assertRaises(ValueError):
            manifest_mod.validate(data)

    def test_manifest_severity_drift_is_rejected(self):
        """A severity the code does not enforce fails at load, not silently later."""
        data = self._broken()
        data["severities"] = [
            "CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO", "BLOCKER",
        ]
        with self.assertRaises(ValueError) as ctx:
            manifest_mod.validate(data)
        message = str(ctx.exception)
        self.assertIn("severities", message)
        self.assertIn("BLOCKER", message)
        self.assertIn("CRITICAL", manifest_mod.load()["severities"])

    def test_not_an_object(self):
        with self.assertRaises(ValueError):
            manifest_mod.validate([])

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            manifest_mod.load(ROOT / "does-not-exist.json")


class TestBaseAgents(unittest.TestCase):
    def test_manifest_lists_base_agents(self):
        manifest = manifest_mod.load()
        self.assertTrue(manifest["base_agents"])
        ids = manifest_mod.agent_ids(manifest)
        for agent_id in manifest["base_agents"]:
            self.assertIn(agent_id, ids)

    def test_unknown_base_agent_rejected(self):
        manifest = copy.deepcopy(manifest_mod.load())
        manifest["base_agents"].append("does_not_exist")
        with self.assertRaises(ValueError):
            manifest_mod.validate(manifest)

    def test_non_string_base_agent_rejected(self):
        manifest = copy.deepcopy(manifest_mod.load())
        manifest["base_agents"] = [1]
        with self.assertRaises(ValueError):
            manifest_mod.validate(manifest)


if __name__ == "__main__":
    unittest.main()
