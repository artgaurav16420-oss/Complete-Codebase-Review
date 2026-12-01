"""Command-line interface for the review pipeline."""

import argparse
import contextlib
import hashlib
import json
import math
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import manifest as manifest_mod
from . import discovery, findings as findings_mod, pipeline, providers, state
from ._version import __version__
from .fileio import is_link_like as _is_link_like

REPO_ROOT = Path(__file__).resolve().parent.parent
ARCHIVE_MAX_ATTEMPTS = 100


def _manifest():
    """Load the manifest or exit with a clear error."""
    try:
        return manifest_mod.load()
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        print("[ERROR] " + str(exc))
        sys.exit(2)


def _agents_override(flag_value, manifest):
    """Return the explicit --agents value, else the manifest's agent variable.

    An explicit empty flag means "no override": it must not fall through to the
    environment, which would select a different agent set than the one the
    caller asked for. The variable is looked up by its stable manifest key, so
    a rename in pipeline.json moves the read with it.
    """
    if flag_value is not None:
        return flag_value.strip() or None
    name = manifest_mod.env_var_name(manifest, "agents", "CODE_REVIEW_AGENTS")
    return os.environ.get(name, "").strip() or None


def _resolve_target(args):
    """Resolve the target path from the positional or --target.

    Raises:
        ValueError: When both are given and disagree, instead of silently
            discarding one and reporting on the wrong directory.
    """
    if args.target and args.target_opt and args.target != args.target_opt:
        try:
            same = Path(args.target).resolve() == Path(args.target_opt).resolve()
        except (OSError, RuntimeError) as exc:
            raise ValueError("cannot resolve target path: {}".format(exc))
        if not same:
            raise ValueError(
                "target given twice: positional {!r} and --target {!r}".format(
                    args.target, args.target_opt
                )
            )
    return args.target or args.target_opt or "."


class _LockRefused(Exception):
    """The run cannot enter the cache section the state lock protects."""


@contextlib.contextmanager
def _state_lock(state_path, writer):
    """Hold the cache state lock, or refuse the section.

    ``writer`` decides two things. A build with no locking primitive cannot
    protect the section: a writer refuses, because it would overwrite a run it
    cannot see, while a reader may continue, because no run on that build can
    hold a lock either. The report also goes to the stream the command uses:
    ``record``'s refusals are its normal output, ``synthesize`` writes them to
    stderr beside its other errors. Raises ``_LockRefused`` when the caller
    must stop.
    """
    stream = sys.stdout if writer else sys.stderr
    with state.StateLock(state_path) as lock:
        if lock.held:
            yield
            return
        if lock.unavailable:
            if writer:
                print(
                    "[ERROR] no lock is available on this build; "
                    "refusing to write the cache without one",
                    file=stream,
                )
            else:
                print(
                    "[WARN] no lock is available on this build; "
                    "continuing without one",
                    file=stream,
                )
                yield
                return
        else:
            # The lock could not be taken: another run holds it, or the lock
            # file could not be opened and it may still be held. Neither the
            # roster nor the results can be trusted to stand still.
            print(
                "[ERROR] could not take the lock on " + str(state_path)
                + "; another run may hold it",
                file=stream,
            )
        raise _LockRefused()


def cmd_plan(args):
    """Print the Phase 1 + Phase 2 plan."""
    data = _manifest()
    try:
        target = _resolve_target(args)
        plan = discovery.plan(
            data, target, effort=args.effort,
            override=_agents_override(args.agents, data),
            max_files=args.max_files,
        )
    except ValueError as exc:
        print("[ERROR] " + str(exc))
        return 2
    if args.json:
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 0
    facts = plan["facts"]
    print(
        f"[PLAN] {plan['target']} - {facts['files']} files, "
        f"{len(facts['languages'])} languages, {facts['test_files']} test files"
    )
    mode = "quick" if plan["quick_mode"] else "full"
    print(f"[PLAN] effort={args.effort} ({mode}) timeout={plan['timeout_sec']}s")
    print(
        f"[PLAN] agents ({len(plan['agents'])}): "
        f"{', '.join(plan['agents'])}"
    )
    if facts["truncated"]:
        print(
            "[WARN] file cap reached; results cover a sample only",
            file=sys.stderr,
        )
    return 0


def _stale_results(root, agent_ids):
    """Return the result files a new record run would otherwise re-ingest.

    Only files count: a directory that happens to be named like a result is
    not one, and archiving it would relocate contents this tool never wrote.
    The suffix is compared case-insensitively so the set matches what
    discovery would find on a case-sensitive filesystem.

    A file named for a planned agent is that agent's result, so it is
    archived even when it is broken. The pipeline's own documents (the
    synthesis report, the model a baseline is read from) are not results:
    find_result refuses them and synthesis never reads them, so they stay
    in the cache where the user put them.

    A cache that cannot be listed is an error, not an empty cache. Reporting
    it as empty would let record succeed with the previous run's results still
    in place, and the next synthesize would ingest them as this run's.
    """
    try:
        entries = sorted(Path(root).iterdir())
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise OSError(
            "could not list " + str(root) + " for stale results: " + str(exc)
        ) from exc
    planned = set(agent_ids)
    stale = []
    for path in entries:
        if path.suffix.lower() != providers.RESULT_SUFFIX:
            continue
        # Discovery skips a link, so archiving one would remove a cache entry
        # this run never writes and synthesis would never read. The move would
        # also relocate a link whose target belongs to someone else.
        if _is_link_like(path) or not path.is_file():
            continue
        # One rule for every name: the pipeline's own documents are not
        # results, whatever they are called. A report saved as
        # phase_<id>.json is that report, and the loader refuses it, so it
        # stays in the cache where the user put it.
        if providers.is_pipeline_document(path):
            continue
        if providers.is_canonical_name(path):
            stale.append(path)
        elif path.stem in planned:
            stale.append(path)
    return stale


def _same_file(path, other):
    """True when path and other name the same file; False when either is gone."""
    try:
        return os.path.samefile(str(path), str(other))
    except OSError:
        return False


def _stale_prompts(root, fresh=()):
    """Return the prompt files a new record run would otherwise leave behind.

    A prompt is the pipeline's own ``phase_<id>.prompt.md`` file. The prefix
    and the suffix are matched case-insensitively, for the same reason the
    result scan is: the host may write a differently-cased name. Only regular
    files count, and a path in ``fresh`` is the prompt this run just wrote, so
    it is not stale.
    """
    try:
        entries = sorted(Path(root).iterdir())
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise OSError(
            "could not list " + str(root) + " for stale prompts: " + str(exc)
        ) from exc
    stale = []
    for path in entries:
        if not path.name.lower().endswith(providers.PROMPT_SUFFIX):
            continue
        if _is_link_like(path) or not path.is_file():
            continue
        if not providers.is_canonical_name(path):
            continue
        if any(_same_file(path, written) for written in fresh):
            continue
        stale.append(path)
    return stale


def _create_archive_dir(base, stamp):
    """Create a uniquely named archive directory under base.

    The timestamp names the common case; the counter covers two runs inside
    the same second. The loop is bounded because a permanent collision means
    the archive parent is not what it appeared to be.
    """
    dest = base / stamp
    suffix = 1
    attempts = 0
    while True:
        attempts += 1
        try:
            dest.mkdir(parents=True)
            return dest
        except FileExistsError as exc:
            if not base.is_dir():
                raise OSError(
                    "archive parent is not a directory: " + str(base)
                ) from exc
            if attempts >= ARCHIVE_MAX_ATTEMPTS:
                raise OSError(
                    "no free archive name under " + str(base)
                    + " after " + str(attempts) + " attempts"
                ) from exc
            dest = base / f"{stamp}-{suffix}"
            suffix += 1


def _move_into_archive(stale, dest):
    """Move stale results into dest, restoring them if any move fails."""
    moved = []
    try:
        for path in stale:
            target = dest / path.name
            shutil.move(str(path), str(target))
            moved.append((path, target))
    except OSError:
        for source, target in reversed(moved):
            try:
                shutil.move(str(target), str(source))
            except OSError as exc:
                print(
                    "[WARN] could not restore archived result {}: {}".format(
                        source, exc
                    ),
                    file=sys.stderr,
                )
        try:
            dest.rmdir()
        except OSError as exc:
            print(
                "[WARN] could not remove archive directory {}: {}".format(
                    dest, exc
                ),
                file=sys.stderr,
            )
        raise


def _archive_results(cache, agent_ids=(), fresh=()):
    """Move previous agent results and prompts aside so they cannot be reused.

    Covers both supported result layouts (``phase_<id>.json`` and bare
    ``<id>.json``) and the canonical ``phase_<id>.prompt.md`` layout.
    ``fresh`` is the prompt paths this run just wrote; they are not stale.
    """
    root = Path(cache)
    stale = []
    seen = set()
    for path in _stale_prompts(root, fresh) + _stale_results(root, agent_ids):
        marker = str(path)
        if marker in seen:
            continue
        seen.add(marker)
        stale.append(path)
    if not stale:
        return 0
    base = root / "previous-results"
    if _is_link_like(base):
        raise OSError("refusing to archive through symlink: " + str(base))
    if base.exists() and not base.is_dir():
        raise OSError("archive parent is not a directory: " + str(base))
    dest = _create_archive_dir(
        base, datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    )
    # The pre-check above and the mkdir are racy: previous-results can be
    # swapped for a link between them and the moves, which would send stale
    # results outside the cache. Re-assert the parent and the created
    # directory right before the moves. A window remains between this check
    # and each shutil.move, and is accepted: an attacker able to rewrite the
    # cache while record runs already controls the archived results.
    if _is_link_like(base):
        raise OSError("refusing to archive through symlink: " + str(base))
    if _is_link_like(dest) or not dest.is_dir():
        raise OSError(
            "archive directory is not a real directory: " + str(dest)
        )
    _move_into_archive(stale, dest)
    return len(stale)


def cmd_record(args):
    """Write agent prompts and initialize pipeline state."""
    data = _manifest()
    try:
        target = _resolve_target(args)
        plan = discovery.plan(
            data, target, effort=args.effort,
            override=_agents_override(args.agents, data),
            max_files=args.max_files,
        )
    except ValueError as exc:
        print("[ERROR] " + str(exc))
        return 2
    cache = Path(args.out)
    try:
        cache.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[ERROR] could not create cache directory: {exc}")
        return 2
    state_path = cache / "ccr-state.json"
    # Record rewrites the whole state file from a snapshot it loads here, so
    # it must hold the same lock synthesize takes to credit a re-review.
    # Without it a credit written in between is silently overwritten.
    try:
        with _state_lock(state_path, writer=True):
            return _record_locked(args, data, plan, cache, state_path)
    except _LockRefused:
        return 2


def _record_locked(args, data, plan, cache, state_path):
    """Write prompts and state for cmd_record, holding the state lock."""
    try:
        current = state.State.load(state_path)
    except (OSError, ValueError) as exc:
        print(f"[ERROR] invalid state in {cache}: {exc}")
        return 2
    try:
        paths = providers.write_prompts(
            data, plan, args.out, skill_dir=args.skill_dir
        )
    except OSError as exc:
        print(f"[ERROR] could not write prompts: {exc}")
        return 2
    archived = 0
    try:
        archived = _archive_results(
            args.out, manifest_mod.agent_ids(data), paths
        )
    except OSError as exc:
        print(f"[ERROR] could not archive stale results: {exc}")
        return 2
    previous = None
    if current is not None and (
        not current.data["target_dir"]
        or current.data["target_dir"] == plan["target"]
    ):
        # A state that predates target recording names no codebase, so it
        # cannot be ruled out as this run's predecessor: its review count is
        # the cache's own history and travels with the new state. A state
        # that names another codebase is that codebase's history and starts
        # over.
        previous = current.data
    # Every record starts a new run. A synthesis still holding the previous
    # run's results must not credit them here: the roster can be identical,
    # so this token is the only thing that tells the two runs apart. It is
    # written by create's first save, not after it.
    token = state.new_run_token()
    current = state.State.create(
        state_path, plan["target"], args.skill_dir, args.effort, token
    )
    if previous is not None:
        # A re-review counts only once synthesize emits its report; an
        # abandoned run must not advance the every-3rd full-rescan rule.
        current.data["re_review_count"] = int(
            previous.get("re_review_count") or 0
        )
        # The signature names the payload of the last synthesis for this
        # target, so it moves with the count. Without it the fresh state has
        # no signature to compare against, and a synthesis that reuses the
        # same results looks like a new review: the same review is counted
        # twice and the full rescan fires early.
        signature = previous.get("last_synth_signature")
        if isinstance(signature, str) and signature:
            current.data["last_synth_signature"] = signature
    current.data["effort"] = args.effort
    current.data["skill_dir"] = args.skill_dir
    current.data["facts"] = plan["facts"]
    current.save()
    current.set_gate("p1_discovery", True)
    current.plan_agents(plan["agents"])
    current.set_step("phase2:awaiting_agent_results")
    if archived:
        print(f"[RECORD] archived {archived} stale file(s)")
    print(f"[RECORD] wrote {len(paths)} prompts to {cache}")
    print(f"[RECORD] run them, then: python -m ccr synthesize --in {cache}")
    return 0


def _planned_from_cache(cache, valid_ids=None):
    """Infer planned agent ids from result JSON files in the cache.

    ``valid_ids`` is the id set the manifest declares. With it the name of a
    file decides: a file named for a planned agent is that agent's result,
    whatever it holds, so a corrupt one reaches the loader and is reported by
    path. Inferring the roster without that rule left the agent out of it,
    and the report went out with the agent missing.
    """
    ids = []
    for agent_id, _path in providers.discover_results(cache, known=valid_ids):
        if agent_id not in ids:
            ids.append(agent_id)
    return ids


def _cache_state(cache):
    """Return the pipeline state for a cache directory, or None."""
    return state.State.load(Path(cache) / "ccr-state.json")


def _resolve_planned(args, cached, valid_ids=None, manifest=None):
    """Resolve the planned agent set: --agents flag, state file, cache scan.

    ``manifest`` lets the flag accept the same id, report-name and display-name
    spellings that ``plan`` and ``record`` accept.
    """
    if args.agents:
        tokens = [
            token.strip() for token in args.agents.split(",") if token.strip()
        ]
        if manifest is not None:
            resolved = [
                discovery.resolve_agent(manifest, token) for token in tokens
            ]
            return list(dict.fromkeys(resolved))
        return list(dict.fromkeys(tokens))
    if cached is not None and cached.data["agents_planned"]:
        return cached.data["agents_planned"]
    return _planned_from_cache(args.cache, valid_ids=valid_ids)


def _check_completion_gate(data, effort, planned, completed, gate_known, args):
    """Return the gate error, or None when partial output is allowed."""
    if args.allow_partial or not gate_known:
        return None
    try:
        pipeline.check_completion(data, effort, planned, completed)
    except RuntimeError as exc:
        return exc
    return None


def _load_synthesis_results(args, planned):
    """Load cached agent results; raise when none are present."""
    results = providers.load_results(args.cache, planned, required=False)
    completed = [agent_id for agent_id in planned if agent_id in results]
    if not completed:
        raise ValueError("no agent results found in " + args.cache)
    return results, completed


def _results_signature(results):
    """Return a stable digest of the agent result payloads a run loaded.

    Re-running synthesize on the same cached payloads is the same review, so
    the digest decides whether the re-review counter advances.
    """
    payload = json.dumps(results, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _emit_synthesis_output(model, args):
    """Write the report model to stdout or files; return the exit code."""
    if not args.out:
        rendered = pipeline.render(model, args.format)
        if "markdown" in rendered:
            sys.stdout.write(rendered["markdown"])
        if "json" in rendered:
            if "markdown" in rendered:
                print("---CCR_JSON_START---")
            print(json.dumps(rendered["json"], indent=2, sort_keys=True))
        return 0
    written = pipeline.write_outputs(model, args.out, fmt=args.format)
    for path in written:
        print("[SYNTHESIZE] wrote " + str(path))
    print(
        f"[SYNTHESIZE] health={model['overall_health']} "
        f"critical={model['critical_issues']} "
        f"debt={model['tech_debt_hours']}h "
        f"agents={model['agent_status']['completed']}/"
        f"{model['agent_status']['total']}"
    )
    return 0


def _load_baseline(path):
    """Load a previous baseline JSON object for trend comparison."""
    if not path:
        return None
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except RecursionError:
        # Not a ValueError: json.load raises it for a document nested past
        # the interpreter limit. The caller reports a bad baseline as an
        # invalid one, not as a traceback.
        raise ValueError("baseline is nested too deeply: " + path)
    if not isinstance(data, dict):
        raise ValueError("baseline must be a JSON object: " + path)
    previous = data.get("tech_debt_hours")
    if previous is not None:
        invalid = isinstance(previous, bool) or not isinstance(
            previous, (int, float)
        )
        if not invalid:
            try:
                invalid = not math.isfinite(previous)
            except OverflowError:
                invalid = True
        if invalid:
            raise ValueError(
                "baseline tech_debt_hours must be a finite number: " + path
            )
    return data


def _persist_review_counter(cached, signature, target, completed=None,
                            run_token="", roster=None):
    """Credit a completed re-review and the run's agents; True on success.

    Re-reads the file instead of saving the snapshot loaded before synthesis:
    a concurrent `record` may have rewritten the state, and saving the stale
    object would drop its planned agents and facts. That record may also have
    pointed the file at another target, in which case this report's count and
    signature belong to the old target and must not be credited here.

    Only a report that reached the user completes the re-review, and a rerun
    on unchanged results is the same review, not a new one. The base is the
    freshly loaded count, not the snapshot taken before synthesis: a
    concurrent run may have advanced it, and `snapshot + 1` would overwrite
    that review. The load and the save are held under one lock, so two
    syntheses cannot read the same count and each write its own increment.

    ``run_token`` is the one this synthesis read. When the state now carries
    a different one, a new run has started under this file: its agents have
    not executed, so this run's results must not be recorded as its
    completions. The re-review still happened, so its count advances.
    """
    with state.StateLock(cached.path) as lock:
        if not lock.held:
            # Another run holds it, or no lock is available. Skipping costs
            # one count, which only delays a full rescan; updating unlocked
            # could lose both increments and leave the two runs fighting
            # over the file.
            if lock.unavailable:
                print(
                    "[WARN] no lock is available on this build; "
                    "re-review counter unchanged",
                    file=sys.stderr,
                )
            else:
                print(
                    "[WARN] state file is locked by another run; "
                    "re-review counter unchanged",
                    file=sys.stderr,
                )
            return False
        return _credit_review(
            cached.path, signature, target, completed, run_token, roster
        )


def _credit_review(state_path, signature, target, completed=None,
                   run_token="", roster=None):
    """Advance the re-review counter and record ingested agents."""
    try:
        fresh = state.State.load(state_path)
        if fresh is None:
            raise ValueError("state file disappeared")
    except (OSError, ValueError) as exc:
        print(
            "[WARN] could not update re-review counter: {}".format(exc),
            file=sys.stderr,
        )
        return False
    stored = fresh.data.get("target_dir") or ""
    if not _same_target(target, stored):
        print(
            "[WARN] state now belongs to " + stored
            + "; re-review counter unchanged",
            file=sys.stderr,
        )
        return False
    if completed is not None and fresh.data.get("run_token") != run_token:
        # A record for the same target may have started a new run while this
        # synthesis was running. Crediting the old run's agents into it
        # would mark agents the new run has not executed as complete and the
        # rest as failed, which can pass the Phase-2 gate with no results on
        # disk. The roster cannot tell the runs apart, because Quick Mode
        # plans the same ids again, so the token decides. The count still
        # moves: this review reached the user either way.
        print(
            "[WARN] state now belongs to a new run; agents not credited",
            file=sys.stderr,
        )
        completed = None
    if fresh.data.get("last_synth_signature") != signature:
        fresh.data["re_review_count"] = (
            fresh.data.get("re_review_count", 0) + 1
        )
    fresh.data["last_synth_signature"] = signature
    if completed is not None:
        # A successful synthesis is what makes a planned agent "completed":
        # the orchestrator runs agents outside ccr, so only this ingestion
        # can make completion_ratio and the resume check tell the truth.
        fresh.record_agents(completed, save=False, roster=roster)
    try:
        fresh.save()
    except OSError as exc:
        # The report is already out; a read-only cache must not turn a
        # successful run into a traceback.
        print(
            "[WARN] could not update re-review counter: {}".format(exc),
            file=sys.stderr,
        )
        return False
    return True


def _same_target(target, stored):
    """True when two target spellings name the same directory.

    resolve() raises on a symlink loop; a target we cannot resolve is not the
    cached one. An empty ``stored`` means the state predates target recording:
    a caller whose data belongs to the cache (the re-review counter) accepts
    that, while a caller attributing codebase facts must not, and checks for
    the empty case before asking.
    """
    if not stored:
        return True
    try:
        return Path(target).resolve() == Path(stored).resolve()
    except (OSError, RuntimeError):
        return False


def _synthesis_context(args, cached):
    """Return (effort, target, facts, re_review_count, counted_state).

    Facts only travel with the run that produced them: a cached state naming
    a different target would report the wrong codebase size, so it is dropped
    with a warning instead.
    """
    effort = args.effort
    if effort is None:
        effort = cached.data.get("effort", "max") if cached is not None else "max"
    # A legacy state can carry target_dir: null, so the cached spelling is only
    # a fallback when it is a real path; otherwise the cache directory, which
    # is where the run wrote, is the best name for the target.
    target = args.target
    if not target and cached is not None:
        target = cached.data.get("target_dir")
    if not target:
        target = args.cache
    if cached is None:
        return effort, target, None, 0, None
    stored = cached.data.get("target_dir") or ""
    if not stored:
        # A state that predates target recording cannot say which codebase its
        # facts describe, so attributing them to the target this run names
        # would put another codebase's size in the report. The review count
        # is not a fact about the codebase: it is the cache's own history, so
        # it travels with the state and keeps advancing. Left at zero it
        # never reaches the every-3rd full rescan.
        print(
            "[WARN] cached state records no target; codebase size omitted",
            file=sys.stderr,
        )
        return (
            effort, target, None, cached.data.get("re_review_count", 0), cached,
        )
    if not _same_target(target, stored):
        print(
            "[WARN] cached facts belong to " + stored
            + "; codebase size omitted",
            file=sys.stderr,
        )
        return effort, target, None, 0, None
    return (
        effort, target, cached.data.get("facts"),
        cached.data.get("re_review_count", 0), cached,
    )


def _gate_is_known(args, cached):
    """True when the planned roster is known well enough to enforce the gate."""
    return bool(args.agents) or (
        cached is not None and bool(cached.data["agents_planned"])
    )


def _warn_rejected(rejected):
    """Explain DA rejections; a whole missing domain is usually an anchor bug."""
    if not rejected:
        return
    print(
        "[WARN] " + str(len(rejected)) + " finding(s) rejected by the DA "
        "gate; they are listed under 'Rejected Findings' in the report. "
        "If a whole domain is missing, check its anchor format.",
        file=sys.stderr,
    )


def cmd_synthesize(args):
    """Merge agent results into a report, enforcing the completion gate."""
    data = _manifest()
    cache = Path(args.cache)
    if not cache.is_dir():
        # There is no cache to lock and nothing to read. Say so plainly
        # instead of reporting a lock that could not be taken.
        print("[ERROR] no agent results found in " + args.cache)
        return 2
    # The roster and the results are read under the same lock record takes
    # while it archives the previous run's results. Without it a concurrent
    # record can move a result between the scan and the load, and the report
    # goes out without the domain that file held. The state is read inside
    # the lock for the same reason: the roster it names is what the lock
    # protects, and a roster read before it can be replaced by a concurrent
    # record.
    state_path = cache / "ccr-state.json"
    try:
        with _state_lock(state_path, writer=False):
            loaded = _load_synthesis_inputs(args, data)
    except _LockRefused:
        return 2
    if loaded is None:
        return 2
    return _emit_synthesis(args, data, loaded)


def _load_synthesis_inputs(args, data):
    """Read the roster and results under the lock. None when it cannot.

    Only the read happens here. Crediting the re-review takes the same lock
    again, so it must happen after this section ends: a second claim on the
    lock from inside it would be refused and the review would never count.
    """
    try:
        cached = _cache_state(args.cache)
    except (OSError, ValueError) as exc:
        print(f"[ERROR] invalid state in {args.cache}: {exc}")
        return None
    # The token names the run this synthesis read. Captured here, under the
    # same lock, and compared again at credit time after that lock is gone.
    run_token = cached.data.get("run_token") if cached is not None else ""
    if not isinstance(run_token, str):
        run_token = ""
    try:
        planned = _resolve_planned(
            args, cached, manifest=data,
            valid_ids=set(manifest_mod.agent_ids(data)),
        )
    except ValueError as exc:
        print("[ERROR] " + str(exc))
        return None
    if not planned:
        print("[ERROR] no agent results found in " + args.cache)
        return None

    effort, target, facts, re_review_count, counted_state = (
        _synthesis_context(args, cached)
    )
    gate_known = _gate_is_known(args, cached)
    if not gate_known:
        print(
            "[WARN] planned agent set unknown (no state, no --agents); "
            "completion gate skipped",
            file=sys.stderr,
        )

    try:
        results, completed = _load_synthesis_results(args, planned)
    except (OSError, ValueError) as exc:
        print("[ERROR] " + str(exc))
        return None
    return {
        "planned": planned,
        "results": results,
        "completed": completed,
        "effort": effort,
        "target": target,
        "facts": facts,
        "re_review_count": re_review_count,
        "counted_state": counted_state,
        "run_token": run_token,
        "gate_known": gate_known,
        # --agents names the part of the roster this synthesis covers. The
        # credit step must not mark the rest failed: they were not asked for.
        "credit_roster": planned if args.agents else None,
    }


def _emit_synthesis(args, data, loaded):
    """Gate, synthesize and write the report. Returns an exit code."""
    planned = loaded["planned"]
    results = loaded["results"]
    completed = loaded["completed"]
    target = loaded["target"]
    gate_error = _check_completion_gate(
        data, loaded["effort"], planned, completed, loaded["gate_known"], args
    )
    if gate_error is not None:
        print("[ERROR] " + str(gate_error))
        print("[ERROR] report blocked; rerun with --allow-partial only if "
              "you accept the missing domains")
        return 1

    try:
        baseline = _load_baseline(args.baseline)
    except (OSError, ValueError) as exc:
        print("[ERROR] invalid baseline: " + str(exc))
        return 2
    try:
        model = pipeline.synthesize(
            data, results, planned, completed=completed, target=target,
            facts=loaded["facts"], baseline=baseline,
            re_review_count=loaded["re_review_count"],
        )
    except ValueError as exc:
        print("[ERROR] " + str(exc))
        return 2
    _warn_rejected(model.get("rejected") or [])
    try:
        code = _emit_synthesis_output(model, args)
    except (OSError, UnicodeError, ValueError) as exc:
        print("[ERROR] could not write report: " + str(exc))
        return 2
    counted_state = loaded["counted_state"]
    if code == 0 and counted_state is not None:
        _persist_review_counter(
            counted_state, _results_signature(results), target, completed,
            loaded["run_token"], loaded["credit_roster"]
        )
    return code


def cmd_validate_results(args):
    """Check agent result files without synthesizing a report."""
    data = _manifest()
    agent_ids = set(manifest_mod.agent_ids(data))
    if args.agents:
        try:
            planned = list(dict.fromkeys(
                discovery.resolve_agent(data, token)
                for token in args.agents.split(",") if token.strip()
            ))
        except ValueError as exc:
            print("[ERROR] " + str(exc))
            return 2
    else:
        planned = _planned_from_cache(
            args.cache, valid_ids=agent_ids
        )
    if not planned:
        print("[ERROR] no agent results found in " + args.cache)
        return 2
    try:
        results = providers.load_results(
            args.cache, planned, required=False
        )
    except (OSError, ValueError) as exc:
        print("[ERROR] " + str(exc))
        return 2
    if not results:
        print("[ERROR] no agent results found in " + args.cache)
        return 2
    # Planned ids are manifest ids: resolve_agent raises on an unknown token
    # and the cache scan filters against the manifest, so ingestion cannot
    # meet an id the manifest lacks. Sharing synthesize's ingestion is what
    # makes the validator accept the same cache the report is built from.
    completed = [agent_id for agent_id in planned if agent_id in results]
    raw, kept, _rejected, malformed = pipeline.ingest_results(
        data, results, completed
    )
    _print_validation(_validation_rows(completed, kept, malformed), args.json)
    if pipeline.malformed_exceeded(len(raw), len(malformed)):
        return 1
    return 0


def _validation_rows(completed, kept, malformed):
    """Count valid and malformed findings per completed agent."""
    per_agent_malformed = {}
    for item in malformed:
        agent_id = item.get("agent")
        per_agent_malformed[agent_id] = per_agent_malformed.get(agent_id, 0) + 1
    rows = [
        {
            "agent": agent_id,
            "valid": 0,
            "malformed": per_agent_malformed.get(agent_id, 0),
        }
        for agent_id in completed
    ]
    by_agent = {row["agent"]: row for row in rows}
    for item in findings_mod.dedup(kept):
        by_agent[item["agent"]]["valid"] += 1
    return rows


def _print_validation(rows, as_json):
    """Write the per-agent validation table as JSON or one line per agent."""
    total_valid = sum(row["valid"] for row in rows)
    total_malformed = sum(row["malformed"] for row in rows)
    if as_json:
        print(json.dumps({
            "agents": rows,
            "valid": total_valid,
            "malformed": total_malformed,
        }, indent=2, sort_keys=True))
        return
    for row in rows:
        print(f"[VALIDATE] {row['agent']}: {row['valid']} valid, "
              f"{row['malformed']} malformed")
    print(f"[VALIDATE] {total_valid} valid, {total_malformed} malformed")


def cmd_eval(args):
    """Score recorded fixtures against expected issues."""
    data = _manifest()
    fixtures = args.fixtures or str(
        REPO_ROOT / "tests" / "fixtures" / "agents"
    )
    expected = args.expected or str(
        REPO_ROOT / "tests" / "expected_issues.json"
    )
    if not Path(fixtures).is_dir() or not Path(expected).is_file():
        print("[ERROR] eval defaults require a source checkout; "
              "pass --fixtures and --expected")
        return 2
    try:
        model, score = pipeline.run_eval(data, fixtures, expected)
    except (OSError, ValueError) as exc:
        print("[ERROR] " + str(exc))
        return 2
    if args.json:
        print(json.dumps(score, indent=2, sort_keys=True))
    else:
        print(
            f"[EVAL] coverage={score['coverage']:.0%} "
            f"precision={score['precision']:.0%} "
            f"matched={score['matched']}/{score['expected']} "
            f"findings={score['findings_total']}"
        )
        if "verified_precision" in score:
            print(
                f"[EVAL] verified_precision={score['verified_precision']:.0%} "
                f"known_false_positives="
                f"{len(score['known_false_positives'])}"
            )
        if score["missing"]:
            print("[EVAL] missing: " + ", ".join(score["missing"]))
    if score["missing"]:
        return 1
    return 0


def _positive_int(value):
    """argparse type: reject zero and negative counts."""
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return number


def build_parser(version=None):
    """Build the argparse parser."""
    parser = argparse.ArgumentParser(
        prog="ccr",
        description="Deterministic core for the Complete Codebase Review pipeline.",
    )
    parser.add_argument(
        "--version", action="version", version="ccr " + (version or __version__)
    )
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan", help="show discovery and agent selection")
    plan.add_argument("target", nargs="?", default=None,
                      help="Target directory (default: current directory).")
    plan.add_argument("--target", dest="target_opt", default=None,
                      help="Target directory (alternative to positional).")
    plan.add_argument("--effort", choices=["max", "min"], default="max")
    plan.add_argument("--agents", default=None)
    plan.add_argument("--max-files", type=_positive_int, default=None)
    plan.add_argument("--json", action="store_true")
    plan.set_defaults(func=cmd_plan)

    record = sub.add_parser("record", help="write agent prompts and state")
    record.add_argument("target", nargs="?", default=None,
                        help="Target directory (default: current directory).")
    record.add_argument("--target", dest="target_opt", default=None,
                        help="Target directory (alternative to positional).")
    record.add_argument("--out", default=".code-review-cache")
    record.add_argument("--effort", choices=["max", "min"], default="max")
    record.add_argument("--agents", default=None)
    record.add_argument("--max-files", type=_positive_int, default=None)
    record.add_argument("--skill-dir", default="")
    record.set_defaults(func=cmd_record)

    synth = sub.add_parser("synthesize", help="merge agent results into a report")
    synth.add_argument("--in", dest="cache", default=".code-review-cache")
    synth.add_argument("--out", default=None)
    synth.add_argument("--target", default="")
    synth.add_argument("--agents", default=None)
    synth.add_argument(
        "--baseline", default=None,
        help="Previous baseline JSON for the tech-debt trend line.",
    )
    synth.add_argument(
        "--effort", choices=["max", "min"], default=None,
        help="Defaults to the effort recorded in ccr-state.json, else max.",
    )
    synth.add_argument(
        "--allow-partial", action="store_true",
        help="Emit a report even when the agent completion gate fails.",
    )
    synth.add_argument(
        "--format", choices=["markdown", "json", "both"], default="markdown"
    )
    synth.set_defaults(func=cmd_synthesize)

    val = sub.add_parser(
        "validate-results", help="check agent results without synthesizing"
    )
    val.add_argument("--in", dest="cache", default=".code-review-cache")
    val.add_argument("--agents", default=None)
    val.add_argument("--json", action="store_true")
    val.set_defaults(func=cmd_validate_results)

    ev = sub.add_parser("eval", help="score fixtures against expected issues")
    ev.add_argument(
        "--fixtures", default=None,
        help="Default: tests/fixtures/agents (source checkout only).",
    )
    ev.add_argument(
        "--expected", default=None,
        help="Default: tests/expected_issues.json (source checkout only).",
    )
    ev.add_argument("--json", action="store_true")
    ev.set_defaults(func=cmd_eval)
    return parser


def main(argv=None):
    """CLI entry point."""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    parser = build_parser(__version__)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
