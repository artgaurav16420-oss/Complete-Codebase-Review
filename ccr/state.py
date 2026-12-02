"""Crash-safe pipeline state for the review orchestrator.

The state file is ground truth across turns. Writes are atomic so a crash
cannot leave a half-written ccr-state.json.
"""

import json
import os
import tempfile
import time
from pathlib import Path

from . import providers

try:
    import fcntl as _fcntl
except ImportError:  # Windows has no flock
    _fcntl = None
try:
    import msvcrt as _msvcrt
except ImportError:  # POSIX has no msvcrt
    _msvcrt = None

PHASES = (1, 2, 3, 4, 5)

GATES = (
    "p1_discovery",
    "p2_analysis",
    "p3_synthesis_da_roadmap",
    "p4_fixplan_approval",
    "p4_fixes_applied",
    "p5_local_loop_clean",
    "p5_tests_pass",
    "p5_pr_created",
)

# Gate that must be true before entering each phase.
PHASE_GATES = {
    2: "p1_discovery",
    3: "p2_analysis",
    4: "p3_synthesis_da_roadmap",
    5: "p4_fixplan_approval",
}

AGENT_STATES = ("completed", "failed")


def completion_key(effort):
    """Return the manifest threshold key for an effort level."""
    return "quick_completion" if effort == "min" else "full_completion"


def completed_ratio(planned, completed):
    """Return completed agents over the planned roster, deduplicated.

    The state file and the synthesis gate answer the same question, so the
    rule lives here once. A merged or hand-edited roster can repeat an id:
    check_completion deduplicates before dividing, and counting a repeat twice
    would either overstate coverage or block a run that finished every agent.
    """
    planned = list(dict.fromkeys(planned or []))
    if not planned:
        return 0.0
    completed = list(dict.fromkeys(completed or []))
    completed = [agent_id for agent_id in completed if agent_id in planned]
    return min(len(completed) / len(planned), 1.0)


def _string_list(name, value):
    """Raise unless value is a JSON array of agent-id strings."""
    if not isinstance(value, list):
        raise ValueError("state " + name + " must be a JSON array")
    for entry in value:
        if not isinstance(entry, str):
            raise ValueError("state " + name + " entries must be strings")


# The one description of the state schema: (default, check, required). A
# missing optional field takes its default on load, a present one runs its
# check, and a required one must be present. A new field is added here once
# and picks up every behaviour. A field with no check (``None``) is written by
# this module only, so a malformed value fails at the consumer that reads it
# rather than being rejected from every older file. ``new_state`` creates the
# required fields with their real values (the phase gates, the resolved
# target), so their defaults here are only what a loaded file may omit.
SCHEMA = {
    "target_dir": ("", None, True),
    "current_phase": (1, None, True),
    "phase_gates": ({}, None, True),
    "agents_planned": ([], _string_list, True),
    "skill_dir": ("", None, False),
    "effort": ("max", None, False),
    "run_token": ("", None, False),
    "current_step": ("", None, False),
    "agents_completed": ([], _string_list, False),
    "agents_failed": ([], _string_list, False),
    "completed_count": (0, None, False),
    "total_agents": (0, None, False),
    "facts": ({}, None, False),
    "re_review_count": (0, None, False),
    "local_loop_iterations": (0, None, False),
    "external_fix_rounds": (0, None, False),
    "last_checkpoint_ts": ("", None, False),
}

# Field values are copied so callers never share the mutable defaults.
DEFAULTS = {name: spec[0] for name, spec in SCHEMA.items()}


def _defaults_copy():
    """Return a fresh copy of the optional state fields."""
    copied = {}
    for key, value in DEFAULTS.items():
        if isinstance(value, dict):
            copied[key] = dict(value)
        elif isinstance(value, list):
            copied[key] = list(value)
        else:
            copied[key] = value
    return copied


def _apply_defaults(data):
    """Fill optional state fields on a loaded dict."""
    if "total_agents" not in data:
        data["total_agents"] = len(data["agents_planned"])
    for name, (default, _check, required) in SCHEMA.items():
        if required or name in data:
            continue
        if isinstance(default, dict):
            data[name] = dict(default)
        elif isinstance(default, list):
            data[name] = list(default)
        else:
            data[name] = default
    try:
        data["re_review_count"] = int(data.get("re_review_count") or 0)
    except (TypeError, ValueError, OverflowError):
        data["re_review_count"] = 0
    # A null token is the legacy empty token, not a distinct run. The
    # synthesis credit step compares this value after normalizing its own
    # read to "", so leaving None here makes a valid state look like a
    # newer run and refuses to credit the agents it just synthesized.
    if not isinstance(data.get("run_token"), str):
        data["run_token"] = ""


def new_run_token():
    """Return a fresh identifier for one record run.

    A synthesis writes its report without holding the state lock, and a
    ``record`` can replace the state file under it while it runs. The roster
    alone cannot tell the two runs apart, because Quick Mode plans the same
    ids again, so the credit step compares this token instead.
    """
    return os.urandom(8).hex()


def new_state(target_dir, skill_dir="", effort="max"):
    """Return a fresh state dict."""
    state = _defaults_copy()
    state.update({
        "target_dir": str(Path(target_dir).resolve()),
        "skill_dir": skill_dir,
        "effort": effort,
        "current_phase": 1,
        "agents_planned": [],
        "phase_gates": {name: False for name in GATES},
    })
    return state


class State:
    """Mutable view over a ccr-state.json file."""

    def __init__(self, path, data):
        self.path = Path(path)
        self.data = data

    @classmethod
    def load(cls, path):
        """Load state from disk. Returns None when the file is absent."""
        state_path = Path(path)
        if not state_path.exists():
            return None
        try:
            with open(state_path, encoding="utf-8") as f:
                data = json.load(f)
        except RecursionError:
            # A document nested past the interpreter limit is structurally
            # broken, like a decode error, and callers already report that
            # as a ValueError naming the file.
            raise ValueError(
                "state file is nested too deeply: " + str(state_path)
            )
        cls._validate(data)
        _apply_defaults(data)
        return cls(state_path, data)

    @classmethod
    def create(cls, path, target_dir, skill_dir="", effort="max",
               run_token=""):
        """Create and persist a fresh state file.

        ``run_token`` is written with the first save. A caller that set it
        after create would leave an empty token on disk if the process died
        in between, and an empty token equals the legacy token an in-flight
        synthesis read from the old state, so that synthesis would credit
        the old run's agents into this one.
        """
        state = cls(path, new_state(target_dir, skill_dir, effort))
        state.data["run_token"] = run_token
        state.save()
        return state

    @staticmethod
    def _validate(data):
        """Reject structurally broken state files."""
        if not isinstance(data, dict):
            raise ValueError("state must be a JSON object")
        for name, (_default, check, required) in SCHEMA.items():
            present = name in data
            if required and not present:
                raise ValueError("state missing key: " + name)
            if present and check is not None:
                check(name, data[name])
        if data["target_dir"] is not None and not isinstance(
            data["target_dir"], str
        ):
            # Null is an old state that predates target recording; the callers
            # treat it as absent. A number or object cannot name a directory
            # and would raise TypeError in the first caller that builds a Path
            # from it, after load() had reported success.
            raise ValueError("state target_dir must be a string")
        if not isinstance(data["phase_gates"], dict):
            raise ValueError("state phase_gates must be a JSON object")
        if isinstance(data["current_phase"], bool):
            raise ValueError(
                "state current_phase must be an integer, not a boolean"
            )
        if data["current_phase"] not in PHASES:
            raise ValueError("invalid phase: " + str(data["current_phase"]))
        for gate in data["phase_gates"]:
            if gate not in GATES:
                raise ValueError("unknown phase gate: " + gate)
        if data["current_phase"] != 1 and not data["phase_gates"].get("p1_discovery"):
            raise ValueError("phase > 1 requires p1_discovery gate")

    def save(self):
        """Write state atomically via a unique temp file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            prefix=self.path.name + ".", suffix=".tmp",
            dir=str(self.path.parent),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(self.data, f, indent=2, sort_keys=True)
                f.write("\n")
            os.replace(tmp, str(self.path))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def set_step(self, step):
        """Record the current sub-step."""
        self.data["current_step"] = step
        self.save()

    def advance(self, phase):
        """Move to a phase, refusing to skip an unpassed gate."""
        if phase not in PHASES:
            raise ValueError("invalid phase: " + str(phase))
        if phase > self.data["current_phase"] + 1:
            raise ValueError("cannot skip phases: " + str(self.data["current_phase"]))
        required = PHASE_GATES.get(phase)
        if required and not self.data["phase_gates"].get(required):
            raise ValueError(required + " gate must pass before advancing")
        self.data["current_phase"] = phase
        self.save()

    def set_gate(self, name, value=True):
        """Set a phase gate by name."""
        if name not in GATES:
            raise ValueError("unknown phase gate: " + name)
        self.data["phase_gates"][name] = bool(value)
        self.save()

    def plan_agents(self, agent_ids):
        """Record the planned agent set."""
        self.data["agents_planned"] = list(agent_ids)
        self.data["total_agents"] = len(agent_ids)
        self.save()

    def record_agents(self, agent_ids, save=True, roster=None):
        """Record the planned agents whose results a synthesis ingested.

        ``synthesize`` used to leave ``agents_completed`` empty, so
        ``completion_ratio`` reported 0/N for a finished run and a resume
        re-spawned every agent. The roster is authoritative: an ingested id
        the plan never named is not progress in this run.

        ``roster`` narrows that denominator to the agents this synthesis was
        asked about (``synthesize --agents``). Without it an unselected
        agent was recorded as failed even though its result existed, which
        rewinds resume and misstates the ratio. A narrowed roster judges
        only its own members: the others keep the bucket they were already
        in, so one subset run cannot erase an earlier one's completions.

        An empty roster is unknown, not zero. ``completion_ratio`` falls back
        to ``total_agents`` there, so rewriting the buckets from a roster
        that names nothing would erase the completions that fallback
        reports and report a finished run as 0%.
        """
        source = roster if roster is not None else self.data["agents_planned"]
        # A roster can repeat an id (a hand-written state or a repeated
        # --agents entry). completion_ratio counts distinct agents, so the
        # buckets must too, or completed_count reports more progress than
        # the ratio does.
        planned = list(dict.fromkeys(source or []))
        if not planned:
            return
        ingested = set(agent_ids)
        if roster is None:
            self.data["agents_completed"] = [
                agent_id for agent_id in planned if agent_id in ingested
            ]
            self.data["agents_failed"] = [
                agent_id for agent_id in planned if agent_id not in ingested
            ]
        else:
            # A narrowed roster judges only its own members. Replacing both
            # buckets would discard what earlier subset runs completed and
            # lower the full-roster ratio, so each member's verdict moves
            # between the buckets and every other id keeps the verdict it
            # already had. An --agents override can name an id the saved
            # plan never had: completion_ratio and merge_resume both ignore
            # those, so the buckets must too, or completed_count reports
            # progress the ratio does not. With no saved plan there is
            # nothing to intersect.
            plan = set(self.data["agents_planned"] or [])
            members = [
                agent_id for agent_id in planned
                if not plan or agent_id in plan
            ]
            completed = list(self.data["agents_completed"])
            failed = list(self.data["agents_failed"])
            for agent_id in members:
                for bucket in (completed, failed):
                    if agent_id in bucket:
                        bucket.remove(agent_id)
                if agent_id in ingested:
                    completed.append(agent_id)
                else:
                    failed.append(agent_id)
            # Unselected ids keep the entries they already had, so a stale
            # entry outside the plan survives the loop, and a hand-edited
            # file can repeat one. completion_ratio counts distinct ids
            # that the plan names, so the stored buckets must too, or
            # completed_count reports progress the ratio does not.
            if plan:
                completed = [a for a in completed if a in plan]
                failed = [a for a in failed if a in plan]
            self.data["agents_completed"] = list(dict.fromkeys(completed))
            self.data["agents_failed"] = list(dict.fromkeys(failed))
        self.data["completed_count"] = len(self.data["agents_completed"])
        if save:
            self.save()

    def record_agent(self, agent_id, status="completed"):
        """Record an agent result. Status is 'completed' or 'failed'."""
        if status not in AGENT_STATES:
            raise ValueError("invalid agent status: " + status)
        if agent_id not in self.data["agents_planned"]:
            raise ValueError("agent was not planned: " + agent_id)
        completed = self.data["agents_completed"]
        failed = self.data["agents_failed"]
        for bucket in (completed, failed):
            if agent_id in bucket:
                bucket.remove(agent_id)
        if status == "completed":
            completed.append(agent_id)
        else:
            failed.append(agent_id)
        self.data["completed_count"] = len(completed)
        self.save()

    def completion_ratio(self):
        """Return completed agents divided by planned agents (0.0 if none).

        The denominator is the planned roster, matching
        ccr.pipeline.check_completion, which shares ``completed_ratio``.
        total_agents is only a fallback for state files written before
        agents_planned was populated: trusting it first lets a stale count
        report 0% for a run that finished.
        """
        planned = list(dict.fromkeys(self.data["agents_planned"] or []))
        if planned:
            return completed_ratio(planned, self.data["agents_completed"])
        total = self.data["total_agents"]
        if not total:
            return 0.0
        # A hand-edited or merged state file can repeat an id; counting it
        # twice would report more than the roster and pass the gate early.
        completed = list(dict.fromkeys(self.data["agents_completed"]))
        return min(len(completed) / total, 1.0)

    def threshold_passed(self, manifest):
        """Return True when enough agents completed to continue."""
        key = completion_key(self.data["effort"])
        return self.completion_ratio() >= manifest["thresholds"][key]


LOCK_SUFFIX = ".lock"
LOCK_WAIT_SEC = 2.0
LOCK_POLL_SEC = 0.05


class StateLock:
    """Exclusive lock around a state read-modify-write, held by the OS.

    ``save`` replaces the file atomically, but load-then-save is still a race:
    two runs can read the same counter and each write its own increment, so
    one is lost. The claim is an OS file lock, which the kernel drops when the
    holding process ends. A lock file that is created and deleted instead
    needs a staleness rule for a crashed holder, and that rule races with
    itself: two contenders judge the same file stale, one replaces it, and the
    other then removes the replacement, so both enter the protected section.

    The wait is bounded. Three outcomes are reported, and the caller tells
    them apart:

    * ``held`` — the lock is taken and the section is protected.
    * ``unavailable`` — no run can hold a lock here: the build has no
      locking primitive, so every run reports the same. A reader may
      proceed, because nothing can be changing the cache underneath it;
      a writer may not, because it would write what it cannot protect.
    * neither — the lock could not be taken: another run holds it, or the
      lock file could not be opened. The caller must not work in the
      section, because it cannot tell which is true and the other run may
      be changing what the section reads.

    A caller that cannot tell the last two apart cannot decide whether it
    may continue, so the flag exists rather than a single "not held".
    The lock file itself is never deleted: removing a locked file is exactly
    what splits one lock into two.
    """

    def __init__(self, path, wait=LOCK_WAIT_SEC):
        self.path = Path(str(path) + LOCK_SUFFIX)
        self.wait = wait
        self.held = False
        self.unavailable = False
        self._handle = None

    def __enter__(self):
        if _msvcrt is None and _fcntl is None:
            # Nothing to take a lock with on this build. Report it
            # unavailable: no run can hold one either, so a reader may work
            # without it while a writer may not.
            self.unavailable = True
            return self
        deadline = time.monotonic() + self.wait
        while True:
            handle = self._open()
            if handle is None:
                # The lock file cannot be opened, so no lock was claimed.
                # Do not call it unavailable: another run may be holding
                # one, and a reader that proceeds on that guess reads a
                # cache that is being changed underneath it.
                return self
            if self._claim(handle):
                self._handle = handle
                self.held = True
                return self
            handle.close()
            if time.monotonic() >= deadline:
                return self
            time.sleep(LOCK_POLL_SEC)

    def _open(self):
        """Open the lock file, creating it; None when that is impossible."""
        try:
            return open(str(self.path), "a+b")
        except OSError:
            # Unwritable directory: same as unlocked.
            return None

    @staticmethod
    def _claim(handle):
        """Take the exclusive lock without blocking; False when it is held."""
        try:
            if _msvcrt is not None:
                # Windows locks a byte range, so the file needs a byte and
                # the pointer must sit at the start of the range.
                handle.seek(0)
                if not handle.read(1):
                    handle.write(b"\0")
                    handle.flush()
                handle.seek(0)
                _msvcrt.locking(handle.fileno(), _msvcrt.LK_NBLCK, 1)
                return True
            if _fcntl is not None:
                _fcntl.flock(handle.fileno(), _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                return True
        except OSError:
            return False
        # No locking primitive on this build. Never report a lock that is not
        # held: callers act on ``held`` to decide whether the section is safe.
        return False

    def __exit__(self, exc_type, exc, tb):
        handle = self._handle
        if handle is not None:
            self._handle = None
            self.held = False
            try:
                if _msvcrt is not None:
                    handle.seek(0)
                    _msvcrt.locking(handle.fileno(), _msvcrt.LK_UNLCK, 1)
                elif _fcntl is not None:
                    _fcntl.flock(handle.fileno(), _fcntl.LOCK_UN)
            except OSError:
                pass  # closing the handle releases the lock anyway
            handle.close()
        return False


def merge_resume(state, cache_dir):
    """Cross-check state against cached agent files; disk wins.

    Only the canonical phase_<agent>.json files count, and only for agents in
    ``agents_planned``: a result left in the cache by an earlier, differently
    scoped run is not evidence of progress in this one, and reporting it as
    drift would make the caller resume agents it never planned. An empty plan
    is treated as unknown and does not filter by name.

    Args:
        state: Loaded State object.
        cache_dir: Directory holding phase_<agent>.json files.

    Returns:
        list: Planned agent ids present on disk but not recorded as completed.
    """
    cache = Path(cache_dir)
    if not cache.is_dir():
        return []
    planned = set(state.data["agents_planned"] or [])
    # providers owns what counts as a result file; discovery also accepts the
    # bare fixture layout, which this cache never uses and which lets a report
    # or a baseline with a findings list pose as an agent.
    on_disk = sorted(
        agent_id for agent_id, path in providers.discover_results(cache)
        if providers.is_canonical_name(path)
    )
    completed = set(state.data["agents_completed"])
    return [
        agent_id for agent_id in on_disk
        if agent_id not in completed and (not planned or agent_id in planned)
    ]
