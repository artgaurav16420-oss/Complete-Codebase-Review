# ccr - Deterministic Core

The `ccr` package is the part of the review that runs without a model:
discovery, agent planning, state, finding normalization, DA checks, tech-debt
aggregation, roadmap, and report rendering. Zero runtime dependencies.

## Source of truth

`ccr/pipeline.json` defines agents, env vars, enums, thresholds, tech-debt
floors, and the version. Documentation tables and `install.py.sha256` are
generated from it:

```bash
python tools/generate.py
python tools/generate.py --check   # CI mode
```

## Modules

| Module | Responsibility |
|--------|----------------|
| `ccr` (`__init__.py`) | Package version only; importing it reads nothing from disk and does not load the manifest |
| `ccr._version` | Generated `__version__` from `pipeline.json`; lets `ccr --version` run without loading the manifest |
| `ccr.__main__` | `python -m ccr` entry point into `ccr.cli.main` |
| `ccr.manifest` | Load and validate `pipeline.json` |
| `ccr.constants` | Severity/verdict/health enums, calibration ranges and the `phase_` prefix; imports nothing from the package, so the loader does not pull in the engine, renderer or providers |
| `ccr.discovery` | Deterministic file/tooling scan; agent selection (override > Quick Mode > dimensions) |
| `ccr.state` | Atomic `ccr-state.json`; phase gates, agent accounting, resume drift detection |
| `ccr.findings` | Severity/verdict normalization, mechanical DA rejection, dedup, roadmap, aggregation |
| `ccr.report` | Markdown and JSON renderers; exercised by `tests/test_report.py` (imports `ccr.report`, renders Markdown and JSON, and asserts both contracts) |
| `ccr.providers` | Prompt generation, result ingestion, fixture replay |
| `ccr.pipeline` | Completion gates, synthesis, eval scoring |
| `ccr.cli` | `plan`, `record`, `synthesize`, `validate-results`, `eval` |
| `ccr.fileio` | UTF-8 write helper used by `pipeline` and `providers` |

## Integration boundary

`ccr` cannot spawn sub-agents. `record` writes `phase_<agent>.prompt.md` for the
host agent to execute; `synthesize` reads `phase_<agent>.json` back. Agent
result shape:

```json
{
  "agent": "security",
  "score": 4,
  "findings": [
    {
      "finding": "[src/db.py:12] — password literal in source → any reader gets it",
      "severity": "CRITICAL",
      "est_hours": 2,
      "finding_type": "hardcoded_secret",
      "tags": ["CWE-798"],
      "da_verdict": "CONFIRMED",
      "evidence": "literal assignment"
    }
  ]
}
```

`tags` are what the eval harness scores against `tests/expected_issues.json`.
`finding_type` optionally names a `tech_debt_floors` key; a missing estimate
takes the floor, and an explicit estimate is raised to at least half the floor
(the documented 0.5x multiplier).

## CLI

| Command | Purpose |
|---------|---------|
| `python -m ccr plan <dir>` | Discovery facts and selected agents (`--json` for machine output) |
| `python -m ccr record <dir> --out <cache>` | Prompts plus initial `ccr-state.json`; archives stale prompts and results |
| `python -m ccr synthesize --in <cache> --out <report>` | Report model to Markdown/JSON; refuses below the completion gate |
| `python -m ccr validate-results --in <cache>` | Malformed-result check over cached `phase_<id>.json` files |
| `python -m ccr eval` | Fixture coverage and precision (list or benchmark spec) |

`synthesize` flags: `--baseline <file>` for the tech-debt trend line,
`--format markdown|json|both` (default `markdown`), `--effort max|min` (defaults
to the state file), and `--allow-partial` to emit a report below the gate.
Exit codes: `0` success; `1` completion gate, a `validate-results`
malformed-findings threshold breach, or eval miss; `2` usage, manifest,
invalid state, unreadable or missing results, malformed agent JSON, a
`synthesize` malformed-findings threshold breach, baseline, cache/report
write error, or a cache lock the run cannot take.

`record` and `synthesize` coordinate through `ccr-state.json.lock` in the
cache: `record` holds it while it archives the previous run's results and
prompts, and `synthesize` holds it while it reads the roster and loads the
results, so a concurrent `record` cannot move a result out from under a
report in flight. The wait is bounded, and a run that cannot take the lock
says why:

| The lock | `record` | `synthesize` |
|----------|----------|--------------|
| taken | writes the cache | reads the cache |
| held by another run | exit 2 | exit 2 |
| the lock file cannot be opened | exit 2 | exit 2 |
| no locking primitive on this build | exit 2 | warns and continues |

The last row is safe for a reader because no run on such a build can hold a
lock, so nothing can be moving the results underneath it. A writer refuses
in every case it cannot hold the lock, because it would write the cache
over a run it cannot see.

## Benchmarks

`ccr eval` accepts either a bare list of issue identifiers
(`tests/expected_issues.json`) or a benchmark object:

```json
{
  "expected_issues": ["tag-a", "CWE-798"],
  "known_false_positives": ["substring identifying a known-bad finding"]
}
```

The Organizer benchmark in `tests/fixtures/organizer/` is a real recorded run
with human-verified precision; see its README.

## Function reference

Signatures below are the public (non-underscore) functions of each module.
All return values are plain dicts/lists unless stated otherwise.

### `ccr` package

| Function | Signature | Returns |
|----------|-----------|---------|
| `_version.__version__` | generated constant | Version string from `pipeline.json`; re-exported as `ccr.__version__`, imported by `cli` before dispatch |

### `ccr.manifest`

| Function | Signature | Returns |
|----------|-----------|---------|
| `load` | `load(path=None)` | Manifest dict; raises `FileNotFoundError` when the file is missing and `ValueError` for invalid JSON or schema |
| `validate` | `validate(data)` | `None`; raises `ValueError` with the first schema problem |
| `apply_settings` | `apply_settings(data)` | `None`; points the findings engine's thread-local settings (security agent id, calibration) at this manifest; `load` calls it, and `pipeline.synthesize` and `pipeline.ingest_results` re-apply the manifest they were handed |
| `agent_ids` | `agent_ids(manifest)` | List of agent ids in manifest order |
| `agent_by_id` | `agent_by_id(manifest, agent_id)` | Agent dict or `None` |
| `report_name` | `report_name(manifest, agent_id)` | Report label; raises `ValueError` for unknown ids |
| `env_var_names` | `env_var_names(manifest)` | List of env-var names |
| `env_var_name` | `env_var_name(manifest, key, fallback)` | The manifest's declared name for the env var with that stable `key`; `fallback` when no entry carries the key, so an older manifest without `key` fields keeps working |
| `floor_for` | `floor_for(manifest, key)` | Float hours; defaults to `1.0` when no floor is defined |

An agent id is also a file name: the prompt is `phase_<id>.prompt.md` and
the result is `phase_<id>.json`, both in the cache root the scan lists. An
id with a path separator would name a file the scan never sees, and an id
with a character the platform rejects in a file name would fail when the
run writes the prompt, so `validate` rejects both.

### `ccr.discovery`

| Function | Signature | Returns |
|----------|-----------|---------|
| `discover` | `discover(target_dir, max_files=None)` | Facts dict (`files`, `bytes`, `languages`, `top_dirs`, `ci`, `truncated`, ...) |
| `active_agents` | `active_agents(manifest, facts)` | Agent ids whose dimensions apply: `base_agents` plus every agent whose `trigger` fact is truthy; `performance` is derived from `code_files >= 20` or any UI file. Raises `ValueError` when a discovery fact is truthy but no agent claims it (a deleted `trigger`); unknown `base_agents` ids are rejected by `manifest.validate` |
| `select_agents` | `select_agents(manifest, facts, effort='max', override=None)` | Planned ids; precedence is override > Quick Mode > dimensions |
| `resolve_agent` | `resolve_agent(manifest, token)` | Canonical agent id for an id, report name, or display name |
| `plan` | `plan(manifest, target_dir, effort='max', override=None, max_files=None)` | `{target, effort, quick_mode, timeout_sec, agents, agent_names, facts}` |

`discover` raises `ValueError` when the target is not a directory or
`max_files < 1`.

### `ccr.state`

| Function | Signature | Returns |
|----------|-----------|---------|
| `completion_key` | `completion_key(effort)` | Manifest threshold key for an effort level |
| `completed_ratio` | `completed_ratio(planned, completed)` | Completed agents over the planned roster, deduplicated; the one ratio rule the state file and the synthesis gate share |
| `new_run_token` | `new_run_token()` | Fresh identifier for one `record` run; the credit step compares it so a synthesis cannot credit agents into a newer run that replanned the same ids |
| `new_state` | `new_state(target_dir, skill_dir='', effort='max')` | Fresh state dict |
| `merge_resume` | `merge_resume(state, cache_dir)` | Canonical `phase_<id>.json` ids present on disk but not recorded as completed, limited to `agents_planned` when that roster is set; an empty roster is treated as unknown, so every canonical id on disk is returned |
| `State.load` | `State.load(path)` | `State` or `None` when absent; rejects a boolean `current_phase` |
| `State.create` | `State.create(path, target_dir, skill_dir='', effort='max', run_token='')` | New `State`, persisted; `run_token` is written with the first save, so an empty token on disk cannot be mistaken for the legacy token an in-flight synthesis read |
| `State.save` | `state.save()` | `None`; atomic write via temp file + `os.replace` |
| `State.set_step` | `state.set_step(step)` | `None`; records the current sub-step |
| `State.advance` | `state.advance(phase)` | `None`; refuses to skip an unpassed gate |
| `State.set_gate` | `state.set_gate(name, value=True)` | `None` |
| `State.plan_agents` | `state.plan_agents(agent_ids)` | `None`; records the planned set |
| `State.record_agents` | `state.record_agents(agent_ids, save=True, roster=None)` | `None`; records the planned agents a synthesis ingested, ignoring ids the plan never named; `roster` narrows the denominator to the agents that synthesis was asked about, and members outside a narrowed roster keep the bucket they were already in |
| `State.record_agent` | `state.record_agent(agent_id, status='completed')` | `None` |
| `State.completion_ratio` | `state.completion_ratio()` | Float completed / planned |
| `State.threshold_passed` | `state.threshold_passed(manifest)` | `bool`; enforces the 75%/66% completion gate |
| `StateLock` | `StateLock(path)` | Context manager; exclusive OS lock (`fcntl`/`msvcrt`) around a state read-modify-write; the kernel drops it on exit, the lock file stays. `lock.held` says the section is protected; `lock.unavailable` says no run on this build can hold a lock (no locking primitive); neither means the lock could not be taken and the caller must refuse |

### `ccr.findings`

| Function | Signature | Returns |
|----------|-----------|---------|
| `normalize_severity` | `normalize_severity(value)` | One of `CRITICAL/HIGH/MEDIUM/LOW/INFO`; unknown -> `LOW` |
| `normalize_verdict` | `normalize_verdict(value)` | One of `CONFIRMED/PLAUSIBLE/QUESTIONABLE/REJECTED/DA-ESCALATION`; unknown -> `QUESTIONABLE` |
| `normalize_anchor` | `normalize_anchor(finding_text)` | Rewrites ASCII separators to the canonical em dash and arrow; idempotent, unchanged when no `[file:line]` anchor or arrow |
| `anchor_parts` | `anchor_parts(finding_text)` | `(file, line, flaw, failure_mode)` or `None` |
| `weasel_hits` | `weasel_hits(text)` | Matched weasel phrases |
| `weasel_hits_outside_anchor` | `weasel_hits_outside_anchor(text)` | Matched weasel phrases in the flaw and failure-mode text only; the `[file:line]` anchor is a location, not a claim, so a path containing a weasel phrase cannot demote a finding |
| `malformed_rejections` | `malformed_rejections(rejected)` | Rejections caused by an empty finding or a text without the canonical `[file:line] — flaw → failure` shape (missing anchor or arrow) |
| `review_findings` | `review_findings(raw_findings, floors=None)` | `(kept, rejected)` after mechanical DA checks; weasel hits stay in `kept` as `QUESTIONABLE` with a `weasel_word` marker |
| `dedup` | `dedup(findings)` | Deduplicated list; same-line findings merge only when their flaw-token sets intersect |
| `assign_ids` | `assign_ids(findings)` | Same list with `F-001` style ids |
| `roadmap_eligible` | `roadmap_eligible(finding)` | `bool`; `REJECTED`, `QUESTIONABLE` and `INFO` are never eligible |
| `place_roadmap` | `place_roadmap(findings, security_domains=None)` | `{1, 2, 3}` phases; quick wins capped at the manifest's `quick_win_cap_hours` (40h default), HIGH never quick-win |
| `find_overlaps` | `find_overlaps(findings)` | Near-identical same-file clusters (auto-merged once) |
| `find_large_file_clusters` | `find_large_file_clusters(findings, min_hours=None)` | Advisory same-file clusters of expensive findings; defaults to the manifest's `large_fix_hours` (8h) |
| `set_security_agent_id` | `set_security_agent_id(agent_id)` | Overrides which agent's HIGH findings are promoted to Phase 1; `None` restores the `security` default |
| `set_calibration` | `set_calibration(calibration)` | Overrides the overlap, large-fix and quick-win constants from a manifest `calibration` object; a missing or out-of-range value restores the engine default |
| `aggregate` | `aggregate(findings, rejected, agents_planned, agents_completed, target='', baseline=None, re_review_count=0)` | Report model consumed by the renderers |

### `ccr.report`

| Function | Signature | Returns |
|----------|-----------|---------|
| `fmt_hours` | `fmt_hours(value)` | `2` -> `"2h"`, `2.5` -> `"2.5h"` |
| `fmt_hours_long` | `fmt_hours_long(value)` | `2` -> `"2 hours"` |
| `render_markdown` | `render_markdown(model)` | Markdown string |
| `validate_markdown` | `validate_markdown(md)` | Error list for missing sections, N/A scores, tech-debt mismatch |
| `render_json` | `render_json(model)` | JSON-ready dict; `INFO` is mapped to `LOW` |

### `ccr.providers`

| Function | Signature | Returns |
|----------|-----------|---------|
| `build_prompt` | `build_prompt(agent, target, skill_dir, manifest_version='')` | Prompt text |
| `prompt_name` | `prompt_name(agent_id)` | Canonical prompt file name, `phase_<id>.prompt.md` |
| `prompt_path` | `prompt_path(out_dir, agent_id)` | `Path` to `phase_<id>.prompt.md` |
| `is_canonical_name` | `is_canonical_name(filename)` | `bool`; the name carries the `phase_` prefix, matched case-insensitively |
| `agent_id_from_name` | `agent_id_from_name(filename)` | Agent id encoded in a result file name, or `None` |
| `discover_results` | `discover_results(out_dir, known=None)` | `(agent_id, Path)` pairs; one definition of "a result file", shared by fixture replay, synthesis and state resume; the suffix is matched case-insensitively; with `known` (the manifest's id set) the name decides, so a corrupt result is reported by path instead of being skipped; the pipeline's own documents are never results, whatever their name |
| `find_result` | `find_result(out_dir, agent_id)` | `Path` or `None`; canonical name wins over the bare fixture layout; a file named for the agent is its result whatever it holds, unless it is one of the pipeline's own documents (the report or the model a baseline is read from), whatever its name |
| `is_pipeline_document` | `is_pipeline_document(path)` | `bool`; the file is one of the pipeline's own documents, so it is not an agent's result |
| `DOCUMENT_KEYS` | `frozenset({'report', 'per_domain_scores', 'overall_health', 'agent_status'})` | Top-level keys the pipeline's own documents carry and an agent result never has |
| `write_prompts` | `write_prompts(manifest, plan, out_dir, skill_dir='')` | Written paths |
| `load_result` | `load_result(path, agent_id)` | Validated result dict; raises `ValueError` |
| `load_results` | `load_results(out_dir, agent_ids, required=True)` | `{agent_id: result}`; `phase_<id>.json` wins over `<id>.json` |
| `RecordedProvider` | `RecordedProvider(fixtures_dir)` | Class holding the fixture dir; `agent_ids(known=None)` lists ids for `ccr eval`, with `known` (the manifest's id set) limiting them to declared agents |
| `RecordedProvider.get` | `provider.get(agent_id)` | Validated result dict; `phase_<id>.json` wins over `<id>.json`, raises `ValueError` when the file is malformed or is one of the pipeline's own documents |

### `ccr.pipeline`

| Function | Signature | Returns |
|----------|-----------|---------|
| `check_completion` | `check_completion(manifest, effort, planned, completed)` | Float completion ratio; raises `RuntimeError` below the gate |
| `ingest_results` | `ingest_results(manifest, results, planned)` | Tuple `(raw, kept, rejected, malformed)`; the one ingestion stage shared by `synthesize` and `validate-results` |
| `synthesize` | `synthesize(manifest, results, planned, completed=None, target='', facts=None, baseline=None, timestamp=None, re_review_count=0)` | Report model |
| `malformed_exceeded` | `malformed_exceeded(raw_count, malformed_count)` | `bool`; the single malformed-results rule shared by `synthesize` and `validate-results` |
| `render` | `render(model, fmt='markdown')` | `{"markdown": ...}`, `{"json": ...}`, or both |
| `write_outputs` | `write_outputs(model, out_path, fmt='markdown')` | Written paths |
| `load_spec` | `load_spec(path)` | 2-tuple `(expected_issues, known_false_positives)`; a bare list yields `([...], [])` |
| `evaluate` | `evaluate(model, expected_issues)` | Dict: `expected`, `matched`, `missing`, `coverage`, `precision`, `findings_total`, `findings_matched`, `rejected` |
| `run_eval` | `run_eval(manifest, fixtures_dir, expected_path)` | Tuple `(model, score)`; with `known_false_positives`, `score["verified_precision"]` counts distinct kept findings matching at least one needle, and the hit needles stay in spec order |

### `ccr.cli` and `ccr.fileio`

| Function | Signature | Purpose |
|----------|-----------|---------|
| `main` | `main(argv=None)` | CLI entry; parses with the generated version before dispatch, returns exit code |
| `cmd_plan` | `cmd_plan(args)` | Implements `plan` |
| `cmd_record` | `cmd_record(args)` | Implements `record` |
| `cmd_synthesize` | `cmd_synthesize(args)` | Implements `synthesize` |
| `cmd_validate_results` | `cmd_validate_results(args)` | Implements `validate-results` |
| `cmd_eval` | `cmd_eval(args)` | Implements `eval` |
| `build_parser` | `build_parser(version=None)` | `argparse` parser for `plan/record/synthesize/validate-results/eval` |
| `write_text` | `write_text(path, text, newline='\n', root=None)` | UTF-8 write with explicit newline (3.9-compatible); `root` confines the write beneath a directory |
| `is_link_like` | `is_link_like(path)` | `bool`; symlinks and, on Windows, directory reparse points (junctions, volume mounts, placeholder folders); a file reparse point that is not a symlink is an ordinary file whose bytes hydrate on read. The one reparse-point predicate for the package |
| `is_reparse_stats` | `is_reparse_stats(info)` | `bool` from an `lstat` result; `True` when the attributes mark a directory reparse point |

## Tests

`tests/test_characterization.py`, `test_cli.py`, `test_cli_lifecycle.py`,
`test_compat.py`, `test_core_guard.py`, `test_coverage_floor.py`,
`test_discovery.py`, `test_env_config.py`, `test_eval.py`, `test_fileio.py`,
`test_findings.py`, `test_generated.py`, `test_install.py`,
`test_uninstall.py`, `test_manifest.py`, `test_metrics.py`,
`test_pipeline.py`, `test_pipeline_core.py`, `test_pipeline_integration.py`,
`test_providers.py`, `test_report.py`, `test_report_json.py`,
`test_repo_gates.py`, `test_smoke.py`, and `test_state.py` cover this package.
