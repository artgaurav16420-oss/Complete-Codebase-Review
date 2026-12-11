# Changelog

## Unreleased

- **Manifest numbers are validated at load**: `tech_debt_floors` values must
  be finite, non-negative numbers and `thresholds.quick_timeout_sec` a
  positive whole number, so a bad floor fails the load instead of flowing
  into `est_hours` or crashing synthesis, and a bad timeout surfaces as the
  `ValueError` the CLI handles. `pipeline.ingest_results` also re-applies
  the manifest it was handed, like `synthesize` already did, and
  `providers.write_prompts` raises a `ValueError` naming an unknown agent
  instead of a bare `StopIteration`.
- **Overlap search is indexed**: `find_overlaps` buckets groups by their
  rarest-token prefix and token count, so findings sharing a frequent
  token no longer force a scan of every prior group; the grouping is
  unchanged (pinned against the naive scan) and 4000 same-file findings
  cluster in ~0.05s instead of ~8s.
- **Dependency pins corrected and scoped**: the Python <3.10 setuptools pin
  moves from 78.1.1 to 82.0.1, the last release whose `requires_python`
  admits 3.9, and coverage is split at Python 3.11 (7.18.0 above it,
  7.16.2 for 3.10, the last release that installs there), so a Dependabot
  bump no longer stalls on the 3.10 leg. Both facts verified against PyPI
  metadata, and the pin windows are guarded by tests.
- **Windows runner runs the coverage gates**: `tests/Test-Windows.ps1`
  mirrors `test.sh` — coverage run, the 85% report gate and the 80%
  per-file floor — instead of a plain unittest discover, and the release
  `windows-test` job installs the `test` extra it needs. The release test
  job now runs the suite once through `bash test.sh` instead of running
  every gate explicitly and then again through the script. Every
  `subprocess.run` in the test suite carries an explicit timeout, guarded
  by a test, as is the per-file floor step in both workflows.
- **API reference completed**: `docs/api/ccr.md` now lists `env_var_name`,
  `completion_key`, `completed_ratio`, `new_run_token`,
  `State.record_agents`, `weasel_hits_outside_anchor`, `is_link_like` and
  `is_reparse_stats`, documents `State.create`'s `run_token`, and names
  `tests/test_repo_gates.py` in the tests inventory. `check()`/`main()` in
  `tools/coverage_floor.py` and `report()` in `tools/metrics.py` carry
  docstrings stating their return contracts.
- **Third-party pins live in the manifest**: CI and release install the
  `test`/`build` extras (`python -m pip install '.[test]'` / `'.[build]'`)
  instead of naming versions inside `run:` shell commands, where Dependabot's
  pip ecosystem cannot see them. coverage is pinned per interpreter
  (7.18.0 on Python 3.11+, 7.16.2 on 3.10, 7.10.7 below it) and build to
  1.6.1 in every workflow, so the declared build environment is the one
  that publishes.
- **Pinned build backend**: `setuptools` is exact-pinned, to 84.2.1 on Python
  3.10+ (the line carrying the CVE-2026-59890 fix) and to 82.0.1 below it,
  the last release that runs on 3.9. The publishing job runs the backend
  version this file was reviewed against, not whatever released since.
- **`run:` pins are guarded**: `tests/test_compat.py` fails if a workflow
  reintroduces a package version string or an unscoped coverage pin.
- **Releases are gated once**: `ci.yml` no longer triggers on `v*` tags, which
  ran the same 16-leg matrix twice for one release; `release.yml` keeps every
  release gate. Its test job runs the suite once under coverage instead of
  twice, keeping the verbose per-test output and the coverage/floor gates.
- **Anchor normalization**: `findings.normalize_anchor` rewrites ASCII separators
  (`[a.py:1] - flaw -> failure`, `-- flaw => failure`, or a missing separator before the flaw)
  into the canonical em dash and arrow before the DA gate runs. A sound finding is no longer
  rejected for punctuation, and `anchor_parts` accepts the same forms.
- **Rejections are reported**: `synthesize` prints a `[WARN]` line with the number of findings
  the DA gate rejected, instead of leaving them only in the report's Rejected Findings section.
- **`CODE_REVIEW_AGENTS` honoured by the CLI**: `plan` and `record` now read the documented
  environment variable as a fallback when `--agents` is absent.
- **Harness-style tests are discovered**: a filename token (`test`, `spec`, `harness`) counts as
  a test file, so repos whose suites live in `tools/*-harness.js` are no longer reported with
  zero tests and silently lose the `test_health` agent.
- **Tests**: normalization, rejection wiring, env fallback, and harness detection cases.
- **Review follow-ups**: the anchor prefix consumes the whole dash run (`[a.py:1] -- flaw` no
  longer leaves a stray hyphen) and accepts one level of nested brackets (`app/[id]/page.tsx`);
  the separator is the last ASCII arrow when no canonical `→` exists, so an arrow inside the
  flaw (`lambda -> proc => nil`) does not split it; an explicit `--agents ""` no longer falls
  back to `CODE_REVIEW_AGENTS`; and the token rule applies only to source extensions and only to
  a trailing marker token (`test.js` and `module-test.js` count, `src/test-utils.js` and
  `docs/load-harness.md` do not).
- **CI**: macOS runs only Python 3.9 and 3.15 in the `ci.yml` and `release.yml` matrices.
  Seven queued macOS jobs overflowed the concurrent macOS runner cap, and GitHub cancelled
  the overflow before it started, failing otherwise-green runs on `main` and on PRs. Linux
  and Windows still cover every interpreter.
- **Review fixes (2026-11-06)**: user-visible behaviour, grouped by area.
  - Results: one definition of "an agent result" shared by synthesis, state
    resume, fixture replay and the record-time archive. The pipeline's own
    documents are never read as an agent's result, a corrupt canonical
    `phase_<id>.json` is reported by path instead of being skipped, and links
    and directories named like results are left alone.
  - State: `ccr-state.json` is read and written under one OS lock, the
    completion ratio divides by the deduplicated planned roster, and a
    hand-edited state (non-string target, roster entries, unbounded counter)
    is rejected at load instead of failing later.
  - Installer: the copy is staged and the previous tree parked, named per run,
    with its timestamps refreshed as the copy walks, so a crash or a concurrent
    run's age sweep cannot delete the only copy. The credential filter matches
    the words a file is named after, including the environment extension. An
    install into its own source tree is refused.
  - Report: cells defuse HTML, Markdown links, bare URLs and emails from agent
    text, and sanitization drops bidi controls and zero-width space while
    keeping ZWJ/ZWNJ. The score validator rejects non-numeric and out-of-range
    cells.
  - Manifest: an agent id must be a usable file name that does not start with
    `phase_`, and an explicit `security_agent_id: null` is refused. Identity
    and calibration are thread-local, so concurrent syntheses cannot overwrite
    each other, and `synthesize` re-applies the manifest it was handed.


## v2.4.0 (2026-10-20)

- **Single source of truth**: `ccr/pipeline.json` generates the env-var tables, agent tables,
  version strings, and installer checksum via `tools/generate.py --check` in CI.
- **Executable core** (`ccr/`): discovery, agent planning, state gates, finding normalization,
  DA filtering, tech-debt aggregation, roadmap, and Markdown/JSON report rendering.
- **CLI**: `python -m ccr plan|record|synthesize|validate-results|eval`.
- **Eval harness**: recorded agent fixtures replayed through synthesis and scored against
  `tests/expected_issues.json`; `missing-test-assertions` replaced by `missing-test-coverage`
  to match the fixture repo.
- **Completion gate**: `synthesize` uses `ccr-state.json:agents_planned` and refuses to emit a
  report below 75% (full) / 66% (Quick Mode); `--allow-partial` overrides explicitly.
- **Severity caps and prompt checks**: documentation-only findings capped at MEDIUM, test-only
  reliability at MEDIUM unless it disables a release gate, HIGH Security findings routed to
  Phase 1, and every agent prompt carries its own domain `checks` block.
- **Write containment**: `ccr.fileio.write_text` keeps prompt and report writes beneath a root
  directory, refusing symlinked roots and paths that resolve outside it; on Windows the opened
  handle's final path is checked too, and the helper stays Python 3.9-compatible.
- **Review follow-ups**: state gates per phase, deduplicated agent accounting, discovery facts
  carried into reports, stale-result archiving on re-record, manifest tech-debt floors applied,
  roadmap phase objects in JSON, uninstall failure exit code, and generated `help.md` version.
- **Organizer benchmark**: first real recorded run with human-verified precision
  (`tests/fixtures/organizer/`), scored via a benchmark spec with known false positives.
- **Packaging**: `ccr` console script and declared build backend.
- **Installer**: `--uninstall`; `onexc` on Python 3.12+ replaces deprecated `onerror`.
- **CI**: generated-file drift check and release provenance workflow.

## v2.3.0 (2026-06-26)

- **Input sanitization**: Unicode normalization, shell command stripping, path validation for bot comments
- **Scoped tool permissions**: Phase 1-3 read-only agents restricted from write operations
- **Per-issue approval**: External loop auto-approve threshold configurable via `CODE_REVIEW_AUTO_APPROVE`
- **GraphQL pagination**: Large PR comment fetching with cursor-based pagination
- **Regex triggers**: Natural-language activation patterns ("review codebase", "run CCR", etc.)
- **New env vars**: `CODE_REVIEW_SANITIZE`, `CODE_REVIEW_AUTO_APPROVE`
- **New files**: `helpers/sanitization.md`, `helpers/github-commands.md`
- **Tests**: 4 new compliance tests for triggers, scoped tools, sanitization, helpers
- **Prompt hardening**: Strict Evidence Rule (file:line anchoring, zero generic advice, blast radius), DA Three-Strike Rejection Rule, weasel word ban with automated validation

## v2.2.0 (2026-06-20)

[#25](https://github.com/artgaurav16420-oss/Complete-Codebase-Review/pull/25)
- **Phase 5 rewrite**: Replaced linear 5e→5f with CodeRabbit-inspired
  review→autofix→re-review loop
- **skills/review/SKILL.md v2.0.0**: Added Phase 1.5 scope flags (`--json`, `-t`, `--base`, etc.),
  Phase 3.5 fix-review cycle, detailed JSON output schema, max-iteration loop control
- **Loop control**: 5e1 (run review) → 5e2 (autofix loop, per-issue
  AskUserQuestion) → 5e3 (loop control, exit on APPROVE/stall/max-iterations)
- **Env vars**: Added `REVIEW_MAX_ITERATIONS` (Phase 5 loop cap)
- **Tests**: Updated Phase 5 tests to match new section names (Autofix Loop, Run Code Review on PR)

## v2.1.0 (2026-06-17)
- **Phase 5**: Independent Review & Test — fresh agent audits all Phase 4 fixes,
  applies corrections, runs full test suite, produces final report
- **SKILL.md**: Added 5a–5h (spawn reviewer, apply corrections, full test suite,
  create PR, run review on PR, fix PR comments, re-test, final report)

## v2.0.1 (2026-05-24)
- **Environment Check**: Added Step 1a to Phase 1 Discovery
- **Output filter**: Added CODE_REVIEW_FILTER env var
- **DA ordering fixed**: Phase 3 order is now Synthesis → DA → Roadmap; DA-ESCALATION findings feed into roadmap
- **SKILL_DIR injection**: karpathy-guidelines.md now resolved via absolute SKILL_DIR injected by orchestrator at spawn time
- **RESOLVED_CACHE_DIR**: cache path resolved once in Phase 1 Step 3, used throughout Phases 3-4 (fixes temp-dir fallback propagation)
- **EST-CONFLICT logging**: Phase 4b reconciliation now logs conflicts and notifies user in fix plan footer
- **Token estimates corrected**: Pre-flight now shows 15K–80K input per agent (was ~5K)
- **Phase 4f**: LOW-ACTIVITY domains now skip agent spawn; previous scores carry forward
- **install.py**: gitignore warning on local fallback install
- **pyproject.toml**: corrected build-backend to setuptools.build_meta
- **CI**: removed invalid update-pip parameter from setup-python action
- **Tests**: dead regex fixed, temp-dir fallback assertion corrected, gitignore warning tests added

## v2.0.0 (2026-05-23)
- **Env vars**: Added `CODE_REVIEW_EFFORT`, `CODE_REVIEW_TIMEOUT_SEC`, `CODE_REVIEW_MAX_FILES`, `CODE_REVIEW_CACHE_DIR`, `CODE_REVIEW_BASELINE`, `CODE_REVIEW_AGENTS`, `CODE_REVIEW_STATUS_INTERVAL`
- **New sections**: Checkpointing, Quick Mode, Sample Output, Changelog
- **Dynamic effort**: Removed hardcoded `model: opus`, effort reads from `CODE_REVIEW_EFFORT` env var
- **Stricter thresholds**: Agent failure threshold changed from `<8 agents` / `≤6` to `75%` (full mode) / `66%` (quick mode)
- **Post-fix verification**: Added Phase 4g to verify fixes didn't introduce issues
- **Cache dir**: All hardcoded `$TEMP_DIR` replaced with `${CODE_REVIEW_CACHE_DIR:-.code-review-cache}`
- **Task invocation example**: Added concrete Task tool usage example in Orchestration
- **Status checkpoint**: Periodic progress logging via `CODE_REVIEW_STATUS_INTERVAL`
- **Cross-platform**: Cache verification fallback to OS temp directories
- **Tests**: Synced compliance and integration tests to match v2.0.0
