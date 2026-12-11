"""Tests for ccr.discovery: facts, agent selection, and planning."""

import copy
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ccr import discovery
from ccr import manifest as manifest_mod
from tests import create_directory_link

ROOT = Path(__file__).resolve().parent.parent
DUMMY = ROOT / "tests" / "dummy_repo"


class _MarkerLastScan:
    """Yield every non-marker entry before any marker-named entry."""

    def __init__(self, handle, marker):
        self._handle = handle
        self._marker = marker

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self._handle.close()

    def __iter__(self):
        entries = list(self._handle)
        for entry in entries:
            if entry.name != self._marker:
                yield entry
        for entry in entries:
            if entry.name == self._marker:
                yield entry


class TestDiscover(unittest.TestCase):
    """Discovery facts for the dummy repository."""

    @classmethod
    def setUpClass(cls):
        cls.facts = discovery.discover(DUMMY)

    def test_counts_files(self):
        self.assertEqual(self.facts["files"], 9)
        self.assertEqual(self.facts["code_files"], 9)

    def test_detects_python(self):
        self.assertEqual(self.facts["languages"], {"Python": 9})

    def test_detects_entry_point(self):
        self.assertIn("app.py", self.facts["entry_points"])

    def test_detects_tests(self):
        self.assertEqual(self.facts["test_files"], 1)

    def test_no_false_tooling(self):
        self.assertEqual(self.facts["ci"], [])
        self.assertEqual(self.facts["containers"], [])
        self.assertEqual(self.facts["dependency_manifests"], [])

    def test_dependency_manifests_and_containers_are_recorded(self):
        # Without this fixture neither the dependency-manifest nor the
        # container branch in discovery.discover runs, so a regression that
        # stopped recording them would only show up as two agents silently
        # vanishing from the next review.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
            (root / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
            (root / "app.py").write_text("print(1)\n", encoding="utf-8")
            facts = discovery.discover(str(root))
            self.assertEqual(facts["dependency_manifests"], ["pyproject.toml"])
            self.assertEqual(facts["containers"], ["Dockerfile"])
            selected = discovery.active_agents(
                manifest_mod.load(), facts
            )
            self.assertIn("dependencies", selected)
            self.assertIn("devops", selected)

    def test_ci_directory_named_like_a_workflow_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print(1)\n", encoding="utf-8")
            workflows = root / ".github" / "workflows"
            workflows.mkdir(parents=True)
            (workflows / "ci.yml").write_text("name: x\n", encoding="utf-8")
            (workflows / "archive.yml").mkdir()
            facts = discovery.discover(str(root))
            self.assertEqual(facts["ci"], [".github/workflows/ci.yml"])

    def test_db_markers_in_service_subdirectory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "server" / "prisma").mkdir(parents=True)
            (root / "server" / "prisma" / "schema.prisma").write_text(
                "datasource db {}\n", encoding="utf-8"
            )
            (root / "server" / "migrations").mkdir()
            (root / "server" / "migrations" / "001_init.sql").write_text(
                "create table t (id int);\n", encoding="utf-8"
            )
            facts = discovery.discover(str(root))
        self.assertEqual(facts["database"], ["migrations", "prisma"])

    def test_db_scan_stops_at_the_depth_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "apps" / "api" / "prisma").mkdir(parents=True)
            (root / "a" / "b" / "c" / "migrations").mkdir(parents=True)
            facts = discovery.discover(str(root))
        self.assertEqual(facts["database"], ["prisma"])

    def test_marker_in_the_tail_of_a_wide_directory_is_found(self):
        # Entries are streamed in order until the visit budget runs out, so a
        # marker at the tail of a directory the budget covers is still seen.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for index in range(20):
                (root / ("aaa_dir_{:02d}".format(index))).mkdir()
            (root / "schema.sql").write_text(
                "create table t (id int);\n", encoding="utf-8"
            )
            real_scandir = os.scandir

            def tailed_scandir(path):
                return _MarkerLastScan(real_scandir(path), "schema.sql")

            visited = []
            real_find = discovery._find_db_markers

            def counting_find(directory, depth, found, budget=None):
                visited.append(directory)
                return real_find(directory, depth, found, budget)

            with mock.patch.object(discovery, "DB_SCAN_MAX_ENTRIES", 50):
                with mock.patch.object(
                        discovery, "_find_db_markers", counting_find):
                    with mock.patch.object(
                            discovery.os, "scandir", tailed_scandir):
                        found = []
                        discovery._find_db_markers(root, 1, found)
        self.assertIn("schema.sql", found)
        # The root plus at most the entry budget of recursed subdirectories,
        # and the scan did recurse rather than give up at the root.
        self.assertGreater(len(visited), 1)
        self.assertLessEqual(len(visited), 21)

    def test_root_marker_is_seen_before_a_wide_subtree_spends_the_budget(self):
        # A wide directory sorts before schema.sql; its subtree must not use
        # the shared budget up before the marker beside it is checked.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wide = root / "aaa_dir"
            wide.mkdir()
            for index in range(20):
                (wide / ("f{:02d}.txt".format(index))).write_text(
                    "x", encoding="utf-8"
                )
            (root / "schema.sql").write_text(
                "create table t (id int);\n", encoding="utf-8"
            )
            with mock.patch.object(discovery, "DB_SCAN_MAX_ENTRIES", 10):
                facts = discovery.discover(str(root))
        self.assertEqual(facts["database"], ["schema.sql"])

    def test_entry_budget_stops_a_wide_directory(self):
        # A wide directory must not be streamed in full when the visit budget
        # is small; the scan stops once the budget is spent.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wide = root / "wide"
            wide.mkdir()
            for index in range(40):
                (wide / ("f{:02d}.txt".format(index))).write_text(
                    "x", encoding="utf-8"
                )
            counted = []
            real_scandir = os.scandir

            class _CountingScan:
                def __init__(self, handle):
                    self._handle = handle

                def __enter__(self):
                    return self

                def __exit__(self, *exc_info):
                    self._handle.close()

                def __iter__(self):
                    for entry in self._handle:
                        counted.append(entry.name)
                        yield entry

            def counting_scandir(path):
                if Path(path) in (root, wide):
                    return _CountingScan(real_scandir(path))
                return real_scandir(path)

            with mock.patch.object(discovery.os, "scandir", counting_scandir):
                found = []
                discovery._find_db_markers(root, 1, found, [10, 10])
        self.assertEqual(found, [])
        # One root entry plus nine of the wide directory's forty.
        self.assertEqual(len(counted), 10)

    def test_linked_migrations_directory_is_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            outside = Path(tmp) / "outside"
            (outside / "migrations").mkdir(parents=True)
            (outside / "migrations" / "001_init.sql").write_text(
                "create table t (id int);\n", encoding="utf-8"
            )
            try:
                create_directory_link(root / "migrations", outside / "migrations")
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))
            facts = discovery.discover(str(root))
        self.assertEqual(facts["database"], [])

    def test_target_is_resolved(self):
        self.assertTrue(self.facts["target"].endswith("dummy_repo"))

    def test_rejects_file_target(self):
        with self.assertRaises(ValueError):
            discovery.discover(DUMMY / "app.py")

    def test_max_files_truncates(self):
        facts = discovery.discover(DUMMY, max_files=3)
        self.assertEqual(facts["files"], 3)
        self.assertTrue(facts["truncated"])

    def test_max_files_zero_or_negative_raises(self):
        for value in (0, -1):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    discovery.discover(DUMMY, max_files=value)

    def test_files_in_tests_dir_count_as_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests" / "helpers.py").write_text("x = 1\n", encoding="utf-8")
            facts = discovery.discover(root)
            self.assertEqual(facts["test_files"], 1)

    def test_ignores_vendor_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
            for ignored in ("node_modules", ".git", "__pycache__"):
                (root / ignored).mkdir()
                (root / ignored / "b.py").write_text("y = 2\n", encoding="utf-8")
            facts = discovery.discover(root)
            self.assertEqual(facts["files"], 1)

    def test_ignores_coverage_report_dirs_but_not_first_party_names(self):
        # htmlcov is a generated report; a first-party package may legitimately
        # be named coverage, so that name must not be excluded.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "coverage").mkdir()
            (root / "coverage" / "report.py").write_text("x = 1\n", encoding="utf-8")
            (root / "htmlcov").mkdir()
            (root / "htmlcov" / "index.html").write_text("<html></html>", encoding="utf-8")
            (root / "htmlcov" / "static.py").write_text("y = 2\n", encoding="utf-8")
            facts = discovery.discover(root)
            self.assertEqual(facts["files"], 1)
            self.assertEqual(facts["code_files"], 1)


class TestActiveAgents(unittest.TestCase):
    """Dimension heuristics select the right agents."""

    @classmethod
    def setUpClass(cls):
        cls.manifest = manifest_mod.load()

    def test_base_set_without_signals(self):
        active = discovery.active_agents(self.manifest, {})
        self.assertEqual(len(active), 7)
        self.assertNotIn("test_health", active)
        self.assertIn("process_quality", active)

    def test_all_signals_select_all_agents(self):
        facts = {
            "test_files": 3, "dependency_manifests": ["pyproject.toml"],
            "ci": [".github/workflows/ci.yml"], "database": ["migrations"],
            "ui_files": 2, "containers": ["Dockerfile"], "code_files": 40,
        }
        active = discovery.active_agents(self.manifest, facts)
        self.assertEqual(len(active), 14)

    def test_manifest_order_is_preserved(self):
        facts = {"test_files": 1, "ci": ["x.yml"]}
        active = discovery.active_agents(self.manifest, facts)
        order = [a["id"] for a in self.manifest["agents"]]
        self.assertEqual(active, [a for a in order if a in active])

    def test_renamed_dimension_agent_keeps_its_dimension(self):
        # ADR-005: the agent id is manifest-owned, so a rename must not strand
        # the dimension its trigger names.
        manifest = copy.deepcopy(self.manifest)
        old_id = "test_health"
        new_id = "test_health_v2"
        for agent in manifest["agents"]:
            if agent["id"] == old_id:
                agent["id"] = new_id
        active = discovery.active_agents(manifest, {"test_files": 1})
        self.assertIn(new_id, active)
        self.assertNotIn(old_id, active)

    def test_removed_dimension_agent_fails_loudly(self):
        # The dimension is still real, but no agent claims its fact any more.
        manifest = copy.deepcopy(self.manifest)
        manifest["agents"] = [
            a for a in manifest["agents"] if a["id"] != "test_health"
        ]
        with self.assertRaises(ValueError) as ctx:
            discovery.active_agents(manifest, {"test_files": 1})
        self.assertIn("test_files", str(ctx.exception))

    def test_override_tolerates_a_trailing_comma(self):
        manifest = manifest_mod.load()
        chosen = discovery.select_agents(
            manifest, {}, override="security,"
        )
        self.assertEqual(chosen, ["security"])

    def test_override_with_no_ids_fails_loudly(self):
        manifest = manifest_mod.load()
        with self.assertRaises(ValueError) as ctx:
            discovery.select_agents(manifest, {}, override=", ,")
        self.assertIn("no agent ids", str(ctx.exception))

    def test_unreadable_nested_directory_raises(self):
        def fake_scandir(path):
            raise OSError("denied")

        with mock.patch.object(discovery.os, "scandir", fake_scandir):
            with self.assertRaises(ValueError) as ctx:
                discovery.discover(str(DUMMY))
        self.assertIn("cannot scan target directory", str(ctx.exception))

    def test_id_wins_over_an_earlier_agents_display_name(self):
        manifest = copy.deepcopy(manifest_mod.load())
        manifest["agents"][0]["name"] = manifest["agents"][1]["id"]
        resolved = discovery.resolve_agent(
            manifest, manifest["agents"][1]["id"]
        )
        self.assertEqual(resolved, manifest["agents"][1]["id"])

    def test_symlinked_ci_directory_is_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print(1)\n", encoding="utf-8")
            outside = root / "outside"
            outside.mkdir()
            (outside / "ci.yml").write_text("name: x\n", encoding="utf-8")
            (root / ".github").mkdir()
            link = root / ".github" / "workflows"
            # A junction stands in for a symlink where Windows lacks the
            # privilege; _is_reparse_dir reads the reparse attribute, which
            # a junction carries too.
            try:
                create_directory_link(link, outside)
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))
            facts = discovery.discover(str(root))
            self.assertEqual(facts["ci"], [])

    def test_symlinked_ci_parent_is_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print(1)\n", encoding="utf-8")
            outside = root / "outside"
            (outside / "workflows").mkdir(parents=True)
            (outside / "workflows" / "ci.yml").write_text(
                "name: x\n", encoding="utf-8"
            )
            try:
                create_directory_link(root / ".github", outside)
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))
            facts = discovery.discover(str(root))
            self.assertEqual(facts["ci"], [])

    def test_ci_tree_is_skipped_when_a_component_is_a_reparse_point(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print(1)\n", encoding="utf-8")
            workflows = root / ".github" / "workflows"
            workflows.mkdir(parents=True)
            (workflows / "ci.yml").write_text("name: x\n", encoding="utf-8")
            with mock.patch.object(
                discovery, "_is_reparse_dir", return_value=True
            ):
                facts = discovery.discover(str(root))
            self.assertEqual(facts["ci"], [])

    def test_symlinked_ci_file_is_not_followed(self):
        # Platform-specific: needs a symlink whose target is a file, which a
        # Windows junction cannot express, so this still skips on a
        # non-elevated Windows host.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print(1)\n", encoding="utf-8")
            (root / "outside.yml").write_text("name: x\n", encoding="utf-8")
            (root / ".github").mkdir()
            try:
                (root / ".github" / "workflows").symlink_to(
                    root / "outside.yml"
                )
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation needs privilege here")
            facts = discovery.discover(str(root))
            self.assertEqual(facts["ci"], [])

    def test_symlinked_workflow_file_is_not_counted(self):
        # Platform-specific: a file symlink is required and a Windows
        # junction can only target a directory, so this skips on a
        # non-elevated Windows host.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print(1)\n", encoding="utf-8")
            (root / "outside.yml").write_text("name: x\n", encoding="utf-8")
            workflows = root / ".github" / "workflows"
            workflows.mkdir(parents=True)
            try:
                (workflows / "linked.yml").symlink_to(root / "outside.yml")
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation needs privilege here")
            facts = discovery.discover(str(root))
            self.assertEqual(facts["ci"], [])


class TestSelectAgents(unittest.TestCase):
    """Selection precedence: override > quick > dimensions."""

    @classmethod
    def setUpClass(cls):
        cls.manifest = manifest_mod.load()
        cls.facts = discovery.discover(DUMMY)

    def test_quick_mode(self):
        agents = discovery.select_agents(self.manifest, self.facts, effort="min")
        self.assertEqual(agents, ["architecture", "code_quality", "security"])

    def test_override_by_id(self):
        agents = discovery.select_agents(
            self.manifest, self.facts, override="security,architecture"
        )
        self.assertEqual(agents, ["architecture", "security"])

    def test_override_by_report_name(self):
        agents = discovery.select_agents(
            self.manifest, self.facts, override="Code Quality"
        )
        self.assertEqual(agents, ["code_quality"])

    def test_override_beats_quick_mode(self):
        agents = discovery.select_agents(
            self.manifest, self.facts, effort="min", override="documentation"
        )
        self.assertEqual(agents, ["documentation"])

    def test_unknown_agent_raises(self):
        with self.assertRaises(ValueError):
            discovery.select_agents(self.manifest, self.facts, override="ghost")

    def test_invalid_effort_raises(self):
        with self.assertRaises(ValueError):
            discovery.select_agents(self.manifest, self.facts, effort="medium")


class TestPlan(unittest.TestCase):
    """Plan assembly."""

    @classmethod
    def setUpClass(cls):
        cls.manifest = manifest_mod.load()

    def test_full_plan_timeout(self):
        plan = discovery.plan(self.manifest, DUMMY)
        self.assertEqual(plan["timeout_sec"], 900)
        self.assertFalse(plan["quick_mode"])
        self.assertEqual(len(plan["agents"]), 8)

    def test_quick_plan_timeout(self):
        plan = discovery.plan(self.manifest, DUMMY, effort="min")
        self.assertEqual(plan["timeout_sec"], 120)
        self.assertTrue(plan["quick_mode"])
        self.assertEqual(len(plan["agent_names"]), 3)

    def test_quick_plan_invalid_timeout_raises_value_error(self):
        # A manifest that never went through load validation must still fail
        # with the ValueError cmd_plan handles, not KeyError/TypeError from
        # int(), and never with a negative timeout in the printed plan.
        from decimal import Decimal
        from fractions import Fraction

        for bad in ("abc", None, -5, 0, [30], 10 ** 400,
                    Decimal("120"), Fraction(120, 1)):
            broken = copy.deepcopy(self.manifest)
            broken["thresholds"]["quick_timeout_sec"] = bad
            with self.subTest(quick_timeout_sec=bad):
                with self.assertRaises(ValueError):
                    discovery.plan(broken, DUMMY, effort="min")
        broken = copy.deepcopy(self.manifest)
        del broken["thresholds"]["quick_timeout_sec"]
        with self.assertRaises(ValueError):
            discovery.plan(broken, DUMMY, effort="min")

    def test_quick_plan_huge_float_timeout_agrees_with_validation(self):
        # A finite float such as 1e308 converts to an int of ~309 digits.
        # Both layers judge the value as loaded: manifest validation
        # accepts it (finite, whole, positive) and the plan returns the
        # same integer, instead of the converted int overflowing a
        # finiteness check that only huge int-typed values can trip.
        broken = copy.deepcopy(self.manifest)
        broken["thresholds"]["quick_timeout_sec"] = 1e308
        manifest_mod.validate(broken)
        plan = discovery.plan(broken, DUMMY, effort="min")
        self.assertEqual(plan["timeout_sec"], int(1e308))

    def test_full_plan_timeout_follows_env_var(self):
        with mock.patch.dict(
                os.environ, {"CODE_REVIEW_TIMEOUT_SEC": "1800"}):
            plan = discovery.plan(self.manifest, DUMMY)
        self.assertEqual(plan["timeout_sec"], 1800)

    def test_timeout_env_var_name_follows_a_manifest_rename(self):
        # The read is keyed on the manifest's stable key, so renaming the
        # variable in pipeline.json moves the read with it. Before, ccr kept
        # honouring the old spelling the code hardcoded.
        renamed = copy.deepcopy(self.manifest)
        for var in renamed["env_vars"]:
            if var.get("key") == "timeout":
                var["name"] = "CCR_TIMEOUT_RENAMED"
        with mock.patch.dict(os.environ, {
                "CODE_REVIEW_TIMEOUT_SEC": "1234",
                "CCR_TIMEOUT_RENAMED": "4321"}):
            plan = discovery.plan(renamed, DUMMY)
        self.assertEqual(plan["timeout_sec"], 4321)

    def test_top_dirs_excludes_synthetic_root(self):
        plan = discovery.plan(self.manifest, DUMMY)
        self.assertNotIn(".", plan["facts"]["top_dirs"])

    def test_max_files_caps_the_db_scan_budget(self):
        # A capped plan carries its cap into the marker scan so discovery
        # stays bounded on a very wide tree.
        seen = []
        real_find = discovery._find_db_markers

        def recording_find(directory, depth, found, budget=None):
            seen.append(list(budget) if budget is not None else None)
            return real_find(directory, depth, found, budget)

        with mock.patch.object(discovery, "_find_db_markers",
                               recording_find):
            plan = discovery.plan(self.manifest, DUMMY, max_files=3)
        self.assertTrue(plan["facts"]["truncated"])
        self.assertEqual(seen[0][0], 3)


class TestReparseStats(unittest.TestCase):
    """A file reparse point is a cloud placeholder, not a link.

    The database and CI marker scans consult this predicate for files too,
    so a file placeholder must not hide its marker from discovery.
    """

    _REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    _DIRECTORY = getattr(stat, "FILE_ATTRIBUTE_DIRECTORY", 0x10)

    def _info(self, attrs):
        fake = mock.Mock()
        fake.st_file_attributes = attrs
        return fake

    def test_directory_reparse_point_is_link_like(self):
        self.assertTrue(
            discovery._is_reparse_stats(
                self._info(self._REPARSE | self._DIRECTORY)
            )
        )

    def test_file_reparse_point_is_not_link_like(self):
        self.assertFalse(
            discovery._is_reparse_stats(self._info(self._REPARSE))
        )

    def test_plain_directory_is_not_link_like(self):
        self.assertFalse(
            discovery._is_reparse_stats(self._info(self._DIRECTORY))
        )


class TestProcessFile(unittest.TestCase):
    def test_updates_state(self):
        import tempfile, os
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / "main.py"
            f.write_text("x", encoding="utf-8")
            state = {
                "files": 0, "total_bytes": 0, "languages": {},
                "top_dirs": {}, "dependency_manifests": [], "containers": [],
                "entry_points": [], "ui_files": 0, "test_files": 0,
            }
            discovery._process_file(f, Path("."), "main.py", f.stat().st_size, state)
            self.assertEqual(state["files"], 1)
            self.assertEqual(state["languages"].get("Python"), 1)
            self.assertNotIn(".", state["top_dirs"])


class TestTestFileDetection(unittest.TestCase):
    """Harness-style suites are tests even without a test_ prefix."""

    def test_harness_named_files_are_tests(self):
        self.assertTrue(discovery._is_test_file(("tools",), "main-harness.js"))
        self.assertTrue(discovery._is_test_file(("tools",), "game_harness.js"))
        self.assertTrue(discovery._is_test_file(("lib",), "parser_spec.rb"))
        # A trailing marker token names a suite with no test directory.
        self.assertTrue(discovery._is_test_file(("src",), "test.js"))
        self.assertTrue(discovery._is_test_file(("src",), "module-test.js"))
        self.assertTrue(discovery._is_test_file(("src",), "module.test.ts"))

    def test_words_containing_test_are_not_tests(self):
        self.assertFalse(discovery._is_test_file(("src",), "contest.js"))
        self.assertFalse(discovery._is_test_file(("src",), "latest.js"))
        self.assertFalse(discovery._is_test_file(("src",), "test-utils.js"))
        self.assertFalse(discovery._is_test_file(("tools",), "smoke.js"))

    def test_documentation_about_a_harness_is_not_a_test(self):
        self.assertFalse(discovery._is_test_file(("docs",), "load-harness.md"))
        self.assertFalse(discovery._is_test_file(("docs",), "harness.txt"))

    def test_detection_builds_no_path_objects(self):
        # Detection runs once per file in the walk; two Path objects per file
        # were most of its cost on a large tree.
        with mock.patch.object(discovery, "Path") as path_cls:
            self.assertTrue(discovery._is_test_file(("src",), "module.test.ts"))
            self.assertFalse(discovery._is_test_file(("src",), "contest.js"))
            path_cls.assert_not_called()

    def test_discover_counts_a_harness_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tools").mkdir()
            (root / "tools" / "main-harness.js").write_text("//", encoding="utf-8")
            (root / "app.js").write_text("//", encoding="utf-8")
            facts = discovery.discover(str(root))
            self.assertEqual(facts["test_files"], 1)


class TestUiFileClassification(unittest.TestCase):
    def _state(self):
        return {
            "files": 0, "total_bytes": 0, "languages": {},
            "top_dirs": {}, "dependency_manifests": [], "containers": [],
            "entry_points": [], "ui_files": 0, "test_files": 0,
        }

    def test_docs_markup_is_not_ui(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "style.css"
            f.write_text("body{}", encoding="utf-8")
            state = self._state()
            discovery._process_file(f, Path("docs"), "style.css", 7, state)
            self.assertEqual(state["ui_files"], 0)

    def test_app_markup_is_ui(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "app.css"
            f.write_text("body{}", encoding="utf-8")
            state = self._state()
            discovery._process_file(f, Path("src"), "app.css", 7, state)
            self.assertEqual(state["ui_files"], 1)

    def test_theme_under_src_is_ui(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "app.css"
            f.write_text("body{}", encoding="utf-8")
            state = self._state()
            discovery._process_file(
                f, Path("src") / "theme", "app.css", 7, state
            )
            self.assertEqual(state["ui_files"], 1)


class TestScanTree(unittest.TestCase):
    def test_limit_one(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(3):
                (root / ("f%d.txt" % i)).write_text("x", encoding="utf-8")
            state = {
                "files": 0, "total_bytes": 0, "languages": {},
                "top_dirs": {}, "dependency_manifests": [], "containers": [],
                "entry_points": [], "ui_files": 0, "test_files": 0,
            }
            truncated = discovery._scan_tree(root, 1, state)
            self.assertTrue(truncated)
            self.assertEqual(state["files"], 1)

    def test_unlimited(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(3):
                (root / ("f%d.txt" % i)).write_text("x", encoding="utf-8")
            state = {
                "files": 0, "total_bytes": 0, "languages": {},
                "top_dirs": {}, "dependency_manifests": [], "containers": [],
                "entry_points": [], "ui_files": 0, "test_files": 0,
            }
            truncated = discovery._scan_tree(root, 0, state)
            self.assertFalse(truncated)
            self.assertEqual(state["files"], 3)

    def test_walk_does_not_fall_back_to_os_walk(self):
        # os.walk classifies every entry with a stat and the walk then stats
        # each file again; the scandir walk takes both from the directory
        # listing, so a large tree is not paid for twice.
        import tempfile
        from pathlib import Path

        def forbidden_walk(*args, **kwargs):
            raise AssertionError("_scan_tree used os.walk")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            (root / "sub" / "a.py").write_text("x = 1\n", encoding="utf-8")
            state = {
                "files": 0, "total_bytes": 0, "languages": {},
                "top_dirs": {}, "dependency_manifests": [], "containers": [],
                "entry_points": [], "ui_files": 0, "test_files": 0,
            }
            with mock.patch.object(discovery.os, "walk", forbidden_walk):
                truncated = discovery._scan_tree(root, 0, state)
        self.assertFalse(truncated)
        self.assertEqual(state["files"], 1)


if __name__ == "__main__":
    unittest.main()
