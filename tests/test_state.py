"""Tests for ccr.state: persistence, gates, and resume."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ccr import manifest as manifest_mod
from ccr import state


class TestStateLifecycle(unittest.TestCase):
    """Create, save, and reload state."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "nested" / "ccr-state.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_writes_file(self):
        state.State.create(self.path, self.tmp.name)
        self.assertTrue(self.path.exists())
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["current_phase"], 1)
        self.assertEqual(data["effort"], "max")

    def test_new_state_preserves_explicit_arguments(self):
        data = state.new_state(self.tmp.name, "/skills/ccr", "min")
        self.assertEqual(data["skill_dir"], "/skills/ccr")
        self.assertEqual(data["effort"], "min")
        created = state.State.create(
            self.path, self.tmp.name, "/skills/ccr", "min"
        )
        self.assertEqual(created.data["skill_dir"], "/skills/ccr")
        self.assertEqual(created.data["effort"], "min")

    def test_roundtrip(self):
        created = state.State.create(self.path, self.tmp.name)
        created.set_step("phase1:discovery")
        loaded = state.State.load(self.path)
        self.assertEqual(loaded.data["current_step"], "phase1:discovery")

    def test_missing_file_returns_none(self):
        self.assertIsNone(state.State.load(self.path))

    def test_a_deeply_nested_state_is_invalid_not_a_crash(self):
        # A document nested past the interpreter limit raises RecursionError
        # before Python 3.14 and parses to a non-object list from 3.14 on.
        # Callers report a broken state as a ValueError naming the file, so
        # either path must arrive as one.
        self.path.parent.mkdir(parents=True)
        self.path.write_text("[" * 20000 + "]" * 20000, encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            state.State.load(self.path)
        message = str(ctx.exception)
        self.assertTrue(
            "nested too deeply" in message
            or "must be a JSON object" in message,
            message,
        )

    def test_create_writes_the_run_token_with_the_first_save(self):
        # A crash between create and a later save must not leave an empty
        # token on disk: an in-flight synthesis holding the legacy empty
        # token would read it as its own run and credit stale results.
        created = state.State.create(
            self.path, self.tmp.name, run_token="tok"
        )
        self.assertEqual(created.data["run_token"], "tok")
        self.assertEqual(
            state.State.load(self.path).data["run_token"], "tok"
        )

    def test_a_null_run_token_loads_as_the_legacy_empty_token(self):
        # synthesize normalizes its own read of the token to "" and only
        # compares, so a null kept as None would read as a different run
        # and refuse to credit a state it had just synthesized.
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "target_dir": str(Path(self.tmp.name).resolve()),
            "current_phase": 1,
            "phase_gates": {},
            "agents_planned": ["security"],
            "run_token": None,
        }), encoding="utf-8")
        loaded = state.State.load(self.path)
        self.assertEqual(loaded.data["run_token"], "")

    def test_no_temp_file_left_behind(self):
        state.State.create(self.path, self.tmp.name)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_failed_serialization_keeps_the_old_state_and_no_temp(self):
        # The cleanup branch exists for exactly this: a write that fails
        # after mkstemp must not leave a temp file or a half-written state.
        created = state.State.create(self.path, self.tmp.name)
        before = self.path.read_text(encoding="utf-8")
        created.data["not_json"] = object()
        with self.assertRaises(TypeError):
            created.save()
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_failed_replace_keeps_the_old_state_and_no_temp(self):
        created = state.State.create(self.path, self.tmp.name)
        before = self.path.read_text(encoding="utf-8")
        with patch("ccr.state.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                created.save()
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_corrupt_state_rejected(self):
        self.path.parent.mkdir(parents=True)
        # Every required key present, so the only thing wrong is the phase:
        # otherwise load() raises on the missing key and never reaches the
        # check this test is named for.
        self.path.write_text(json.dumps({
            "target_dir": self.tmp.name,
            "current_phase": 9,
            "phase_gates": {},
            "agents_planned": [],
        }), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            state.State.load(self.path)
        self.assertIn("invalid phase", str(caught.exception))

    def test_boolean_phase_rejected(self):
        # True == 1, so the membership check alone lets a boolean through as
        # phase 1. A bool is not a phase, whatever it compares equal to.
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "target_dir": self.tmp.name,
            "current_phase": True,
            "phase_gates": {},
            "agents_planned": [],
        }), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            state.State.load(self.path)
        self.assertIn("boolean", str(caught.exception))

    def test_float_phase_still_matches_an_integer_phase(self):
        # Float handling is deliberately unchanged: 1.0 == 1.
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "target_dir": self.tmp.name,
            "current_phase": 1.0,
            "phase_gates": {},
            "agents_planned": [],
        }), encoding="utf-8")
        loaded = state.State.load(self.path)
        self.assertEqual(loaded.data["current_phase"], 1.0)

    def test_numeric_target_dir_rejected(self):
        # A hand-edited state with a number here loads as valid and then
        # raises TypeError in the first caller that builds a Path from it.
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "target_dir": 5,
            "current_phase": 1,
            "phase_gates": {},
            "agents_planned": [],
        }), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            state.State.load(self.path)
        self.assertIn("target_dir must be a string", str(caught.exception))

    def test_non_string_roster_entries_rejected(self):
        # dict.fromkeys runs on these in completion_ratio, so an object entry
        # raised TypeError after load() had already reported success.
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "target_dir": self.tmp.name,
            "current_phase": 1,
            "phase_gates": {},
            "agents_planned": [{}],
        }), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            state.State.load(self.path)
        self.assertIn("agents_planned entries must be strings",
                      str(caught.exception))

    def test_non_string_completed_entries_rejected(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "target_dir": self.tmp.name,
            "current_phase": 1,
            "phase_gates": {},
            "agents_planned": ["security"],
            "agents_completed": [None],
        }), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            state.State.load(self.path)
        self.assertIn("agents_completed entries must be strings",
                      str(caught.exception))

    def test_a_schema_entry_describes_default_and_check_together(self):
        # One description: a field added to SCHEMA once is both defaulted on
        # load and validated when present, without editing DEFAULTS,
        # new_state or _validate.
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "target_dir": self.tmp.name,
            "current_phase": 1,
            "phase_gates": {},
            "agents_planned": [],
        }), encoding="utf-8")
        state.SCHEMA["probe"] = (7, state._string_list, False)
        try:
            loaded = state.State.load(self.path)
            self.assertEqual(loaded.data["probe"], 7)
            with self.assertRaises(ValueError) as caught:
                state.State._validate(dict(loaded.data, probe=["ok", 1]))
            self.assertIn("probe entries must be strings", str(caught.exception))
        finally:
            del state.SCHEMA["probe"]

    def test_minimal_state_gets_defaults(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "target_dir": str(Path(self.tmp.name).resolve()),
            "current_phase": 1,
            "phase_gates": {},
            "agents_planned": ["security", "code_quality"],
        }), encoding="utf-8")
        loaded = state.State.load(self.path)
        self.assertEqual(loaded.data["total_agents"], 2)
        self.assertEqual(loaded.data["agents_completed"], [])
        self.assertEqual(loaded.completion_ratio(), 0.0)

    def test_infinite_re_review_count_is_normalized(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(
            '{"target_dir": ".", "current_phase": 1, "phase_gates": {}, '
            '"agents_planned": [], "re_review_count": 1e999}',
            encoding="utf-8",
        )
        loaded = state.State.load(self.path)
        self.assertEqual(loaded.data["re_review_count"], 0)

    def test_list_phase_gates_rejected(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "target_dir": self.tmp.name,
            "current_phase": 1,
            "phase_gates": [],
            "agents_planned": [],
        }), encoding="utf-8")
        with self.assertRaises(ValueError):
            state.State.load(self.path)


class TestGates(unittest.TestCase):
    """Phase and gate guards."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ccr-state.json"
        self.state = state.State.create(self.path, self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_advance_without_discovery_raises(self):
        with self.assertRaises(ValueError):
            self.state.advance(2)

    def test_advance_after_gate(self):
        self.state.set_gate("p1_discovery", True)
        self.state.advance(2)
        self.assertEqual(self.state.data["current_phase"], 2)

    def test_advance_requires_phase_two_gate(self):
        self.state.set_gate("p1_discovery", True)
        self.state.advance(2)
        with self.assertRaises(ValueError):
            self.state.advance(3)
        self.state.set_gate("p2_analysis", True)
        self.state.advance(3)
        self.assertEqual(self.state.data["current_phase"], 3)

    def test_cannot_skip_phase(self):
        self.state.set_gate("p1_discovery", True)
        with self.assertRaises(ValueError):
            self.state.advance(3)

    def test_invalid_phase(self):
        with self.assertRaises(ValueError):
            self.state.advance(9)

    def test_unknown_gate(self):
        with self.assertRaises(ValueError):
            self.state.set_gate("p9_done")

    def test_gate_roundtrip(self):
        self.state.set_gate("p5_tests_pass", True)
        loaded = state.State.load(self.path)
        self.assertTrue(loaded.data["phase_gates"]["p5_tests_pass"])


class TestAgents(unittest.TestCase):
    """Agent accounting and thresholds."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = state.State.create(
            Path(self.tmp.name) / "ccr-state.json", self.tmp.name
        )
        self.state.plan_agents(["security", "architecture", "documentation"])
        self.manifest = manifest_mod.load()

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_requires_planned_agent(self):
        with self.assertRaises(ValueError):
            self.state.record_agent("ghost")

    def test_invalid_status(self):
        with self.assertRaises(ValueError):
            self.state.record_agent("security", status="maybe")

    def test_completed_count(self):
        self.state.record_agent("security")
        self.state.record_agent("architecture")
        self.assertEqual(self.state.data["completed_count"], 2)
        self.assertAlmostEqual(self.state.completion_ratio(), 2 / 3)

    def test_failed_moves_agent(self):
        self.state.record_agent("security")
        self.state.record_agent("security", status="failed")
        self.assertEqual(self.state.data["agents_completed"], [])
        self.assertEqual(self.state.data["agents_failed"], ["security"])

    def test_record_agents_counts_only_the_planned_roster(self):
        self.state.record_agents(["security", "ghost"])
        self.assertEqual(self.state.data["agents_completed"], ["security"])
        self.assertEqual(
            self.state.data["agents_failed"], ["architecture", "documentation"]
        )
        self.assertEqual(self.state.data["completed_count"], 1)

    def test_a_repeated_roster_id_is_counted_once(self):
        # A hand-written state or a repeated --agents entry can list an id
        # twice. completion_ratio dedupes, so completed_count must too.
        self.state.data["agents_planned"] = ["security", "security"]
        self.state.record_agents(["security"])
        self.assertEqual(self.state.data["agents_completed"], ["security"])
        self.assertEqual(self.state.data["completed_count"], 1)
        self.assertEqual(self.state.completion_ratio(), 1.0)

    def test_a_subset_synthesis_keeps_an_earlier_subset_completion(self):
        # Each --agents run judges only its own members. Replacing both
        # buckets would forget the first run's completion and report 1/3
        # for a roster that is two-thirds done.
        self.state.record_agents(["security"], roster=["security"])
        self.state.record_agents(["architecture"], roster=["architecture"])
        self.assertEqual(
            self.state.data["agents_completed"],
            ["security", "architecture"],
        )
        self.assertEqual(self.state.data["agents_failed"], [])
        self.assertAlmostEqual(self.state.completion_ratio(), 2 / 3)

    def test_a_subset_synthesis_moves_its_own_member_to_failed(self):
        # The narrowed run's verdict still wins for the ids it names: an
        # agent whose result is gone is failed, and only that agent moves.
        self.state.record_agents(["security"], roster=["security"])
        self.state.record_agents([], roster=["security"])
        self.assertEqual(self.state.data["agents_completed"], [])
        self.assertEqual(self.state.data["agents_failed"], ["security"])

    def test_a_subset_roster_entry_outside_the_plan_is_not_counted(self):
        # --agents can name an id the saved plan never had. The ratio and
        # resume ignore it, so completed_count must not report it.
        self.state.data["agents_planned"] = ["security"]
        self.state.record_agents(
            ["security", "ghost"], roster=["security", "ghost"]
        )
        self.assertEqual(self.state.data["agents_completed"], ["security"])
        self.assertEqual(self.state.data["completed_count"], 1)
        self.assertEqual(self.state.completion_ratio(), 1.0)

    def test_a_subset_synthesis_dedupes_an_earlier_duplicate(self):
        # The narrowed path carries the buckets forward for unselected ids,
        # so a duplicate already in the file survives it. completion_ratio
        # deduplicates, so completed_count must report the same number.
        self.state.data["agents_completed"] = ["security", "security"]
        self.state.record_agents(["architecture"], roster=["architecture"])
        self.assertEqual(
            self.state.data["agents_completed"], ["security", "architecture"]
        )
        self.assertEqual(self.state.data["completed_count"], 2)
        self.assertAlmostEqual(self.state.completion_ratio(), 2 / 3)

    def test_a_stale_completion_outside_the_plan_is_not_counted(self):
        # The narrowed path carries the buckets forward for unselected ids,
        # so an id the plan never named survives it. completion_ratio drops
        # it, so completed_count must not report it.
        self.state.data["agents_completed"] = ["ghost"]
        self.state.record_agents(["security"], roster=["security"])
        self.assertEqual(self.state.data["agents_completed"], ["security"])
        self.assertEqual(self.state.data["completed_count"], 1)
        self.assertAlmostEqual(self.state.completion_ratio(), 1 / 3)

    def test_record_agents_leaves_an_unknown_roster_alone(self):
        # An empty roster is unknown, not zero: completion_ratio falls back to
        # total_agents there, and rewriting the buckets from a roster that
        # names nothing would report a finished run as 0% and re-spawn every
        # agent on resume.
        data = self.state.data
        data["agents_planned"] = []
        data["agents_completed"] = ["security"]
        data["completed_count"] = 1
        self.state.record_agents(["architecture"])
        self.assertEqual(data["agents_completed"], ["security"])
        self.assertEqual(data["completed_count"], 1)
        self.assertAlmostEqual(self.state.completion_ratio(), 1 / 3)

    def test_threshold_pass(self):
        for agent_id in ("security", "architecture", "documentation"):
            self.state.record_agent(agent_id)
        self.assertTrue(self.state.threshold_passed(self.manifest))

    def test_threshold_fail(self):
        self.state.record_agent("security")
        self.assertFalse(self.state.threshold_passed(self.manifest))

    def test_merge_resume_finds_disk_results(self):
        cache = Path(self.tmp.name) / "cache"
        cache.mkdir()
        (cache / "phase_security.json").write_text(
            '{"agent": "security", "score": 5, "findings": []}', encoding="utf-8"
        )
        drift = state.merge_resume(self.state, cache)
        self.assertEqual(drift, ["security"])

    def test_merge_resume_ignores_non_result_files(self):
        cache = Path(self.tmp.name) / "cache"
        cache.mkdir()
        (cache / "phase_notes.json").write_text("{}", encoding="utf-8")
        (cache / "phase_ghost.json").write_text(
            '{"agent": "ghost", "score": 5, "findings": []}', encoding="utf-8"
        )
        # A bare-layout file is a fixture, not this cache's result.
        (cache / "architecture.json").write_text(
            '{"agent": "architecture", "findings": []}', encoding="utf-8"
        )
        self.assertEqual(state.merge_resume(self.state, cache), [])

    def test_merge_resume_reports_unreadable_canonical_result(self):
        # A phase_<id>.json that will not parse is a result to redo, not a
        # missing one: the agent did run and its output is unusable.
        cache = Path(self.tmp.name) / "cache"
        cache.mkdir()
        (cache / "phase_architecture.json").write_text("not json", encoding="utf-8")
        self.assertEqual(state.merge_resume(self.state, cache), ["architecture"])

    def test_merge_resume_missing_dir(self):
        self.assertEqual(
            state.merge_resume(self.state, Path(self.tmp.name) / "nope"), []
        )

    def test_duplicate_completed_ids_do_not_inflate_the_ratio(self):
        # A hand-edited or merged state file can repeat an id; counting it
        # twice would report more than the roster and pass the gate early.
        # One planned agent is left out on purpose: a count that does not
        # deduplicate would report a full roster here, and the test would
        # not notice the difference.
        for agent_id in ("security", "security", "architecture", "architecture"):
            self.state.data["agents_completed"].append(agent_id)
        self.assertAlmostEqual(self.state.completion_ratio(), 2 / 3)
        self.state.data["agents_completed"].extend(["security", "architecture"])
        self.assertEqual(self.state.completion_ratio(), 2 / 3)

    def test_duplicate_planned_ids_do_not_lower_the_ratio(self):
        # check_completion deduplicates the roster before dividing, so the
        # same repeat must not inflate the denominator here and block the gate
        # after every distinct agent finished.
        self.state.data["agents_planned"] = [
            "security", "security", "architecture", "architecture",
        ]
        self.state.data["agents_completed"] = ["security", "architecture"]
        self.assertEqual(self.state.completion_ratio(), 1.0)


class TestStateLock(unittest.TestCase):
    """The advisory lock around a state read-modify-write."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ccr-state.json"

    def test_held_lock_is_released(self):
        with state.StateLock(self.path) as lock:
            self.assertTrue(lock.held)
            self.assertTrue(lock.path.exists())
        # The file stays: deleting a lock file is what lets two contenders
        # take the same claim. Its release is the kernel dropping the lock.
        self.assertTrue(lock.path.exists())
        with state.StateLock(self.path, wait=0.05) as again:
            self.assertTrue(again.held)

    def test_a_second_holder_does_not_wait_forever(self):
        with state.StateLock(self.path):
            with state.StateLock(self.path, wait=0.05) as second:
                self.assertFalse(second.held)
                # Another run holds it, which is not the same as there being
                # no lock to take: the caller must refuse the section.
                self.assertFalse(second.unavailable)

    def test_an_abandoned_lock_file_does_not_block(self):
        # A crashed holder leaves the file but no OS lock behind, so the next
        # run takes it over without any staleness rule of its own.
        lock_path = Path(str(self.path) + state.LOCK_SUFFIX)
        lock_path.write_text("", encoding="utf-8")
        old = time.time() - 120
        os.utime(str(lock_path), (old, old))
        with state.StateLock(self.path, wait=0.05) as lock:
            self.assertTrue(lock.held)

    def test_unsupported_or_unwritable_lock_path_still_runs(self):
        missing = Path(self.tmp.name) / "absent" / "ccr-state.json"
        with state.StateLock(missing, wait=0.05) as lock:
            self.assertFalse(lock.held)
            # The lock file cannot be opened, so no lock was claimed. That is
            # not the same as "no run can hold a lock": another run may be
            # holding one, so the caller must refuse the section.
            self.assertFalse(lock.unavailable)

    def test_no_locking_primitive_reports_the_lock_unheld(self):
        # Claiming a lock that was never taken would let record and the
        # re-review counter race on a build without fcntl/msvcrt. Report it
        # unheld instead, and do not sit out the full wait either.
        started = time.monotonic()
        with patch.object(state, "_msvcrt", None), \
             patch.object(state, "_fcntl", None):
            with state.StateLock(self.path) as lock:
                self.assertFalse(lock.held)
                # There is no locking primitive, so there is no lock to take:
                # that is different from another run holding one.
                self.assertTrue(lock.unavailable)
        self.assertLess(time.monotonic() - started, 1.0)


if __name__ == "__main__":
    unittest.main()
