# Complete Codebase Review Help

> **Version**: Synced with SKILL.md v2.4.0 — check `pyproject.toml` or run `python install.py --version` for the installed version.

This skill conducts a complete, multi-dimensional, read-only audit of your codebase and produces an actionable, prioritized roadmap without making immediate changes.

## 🔧 Environment Variables

You can configure the execution behavior by exporting these environment variables before invoking the agent:

> **Source of truth:** `SKILL.md` in the installed skill directory is the canonical reference for all environment variables. This page may be a subset.

<!-- BEGIN GENERATED: help-env-vars -->

*   `CODE_REVIEW_EFFORT` (default: `max`): Execution effort. Set to `min` for Quick Mode.
*   `CODE_REVIEW_TIMEOUT_SEC` (default: `900`): Agent timeout in seconds.
*   `CODE_REVIEW_MAX_FILES` (default: `(unlimited)`): Max files to scan.
*   `CODE_REVIEW_CACHE_DIR` (default: `.code-review-cache`): Directory for checkpointing.
*   `CODE_REVIEW_BASELINE` (default: `ccr-baseline.json`): Baseline JSON file name.
*   `CODE_REVIEW_AGENTS` (default: `(all applicable)`): Comma-separated agent names to run. Defaults to all 14, filtered by project dimensions.
*   `CODE_REVIEW_STATUS_INTERVAL` (default: `300`): Minimum seconds between event-driven status log lines ('X/Y agents completed'). Status is emitted on agent result receipt, not on a background timer.
*   `CODE_REVIEW_FILTER` (default: `all`): Output filter. Set to `critical-high` to show only CRITICAL and HIGH severity findings in the report.
*   `REVIEW_MAX_ITERATIONS` (default: `3`): Maximum review-fix loop iterations in Phase 5. Set higher for thorough PR quality gates.
*   `CODE_REVIEW_SANITIZE` (default: `true`): Enable input sanitization for bot comments (Unicode normalization, path validation, shell command stripping).
*   `CODE_REVIEW_AUTO_APPROVE` (default: `none`): Auto-approve threshold for external loop fixes. `all` = auto-apply everything, `low` = only LOW/MEDIUM, `none` = require approval for all.
*   `CODE_REVIEW_FORMAT` (default: `markdown`): Output format. `markdown` = human-readable report, `json` = machine-parseable report, `both` = both formats.

<!-- END GENERATED: help-env-vars -->

## ⚡ Quick Mode

To run a rapid, surface-level assessment, use Quick Mode by exporting `CODE_REVIEW_EFFORT=min`. In Quick Mode:
*   Timeouts drop to the manifest's `quick_timeout_sec` (120 seconds) in `ccr plan`'s facts; the prompt pipeline still waits `CODE_REVIEW_TIMEOUT_SEC` per agent, so export `CODE_REVIEW_TIMEOUT_SEC=120` for the same wall time.
*   The review focuses on the core 3 specialist agents.
*   The target codebase is aggressively sampled (~10% limit).

## 🔒 Read-Only Guarantee

Phases 1 through 3 of this skill are strictly **read-only**. The agents will not alter your source code, configuration, or structural directories. Only Phase 4 generates code fixes from the review, and it applies them only after you approve individual tasks. Phase 5b then corrects those same fixes without a second approval, as described next.

**Phase 5 (Independent Review & Test):** After Phase 4 fixes are applied, Phase 5 audits all changes, applies its own corrections to those fixes in Phase 5b without a second approval, and runs the full project test suite to ensure nothing was broken before finalizing.

## 💾 Checkpointing & Trend Tracking

Phase outputs and agent findings are cached in `$RESOLVED_CACHE_DIR` (default: `.code-review-cache/`). If the default cache directory is not writable, the system falls back to the OS temporary directory (`$TEMP` on Windows, `$TMPDIR` on Unix).

### Baseline Snapshots

After the fix plan is generated (Phase 4), a baseline snapshot is saved to `$RESOLVED_CACHE_DIR/$CODE_REVIEW_BASELINE` (default: `ccr-baseline.json`). This snapshot captures:

| Field | Description |
|-------|-------------|
| `health_score` | Overall health: GREEN/YELLOW/RED |
| `tech_debt_hours` | Total estimated tech debt |
| `critical_count` | Number of CRITICAL findings |
| `per_domain_scores` | Score per domain (0-10) |
| `per_domain_open_findings` | CRITICAL/HIGH counts per domain |

On re-review, the system compares against the previous baseline and reports trends:

```markdown
### Trend vs Previous Baseline
- **Health**: YELLOW → YELLOW (stable)
- **Tech Debt**: 120h → 95h (↓21%)
- **Critical Issues**: 5 → 2 (↓60%)
```

### Low-Activity Domains

Domains with zero CRITICAL and zero HIGH open findings are marked `[LOW-ACTIVITY]` on re-review. These domains are excluded from re-analysis — their previous scores carry forward in the trend table, reducing analysis time.

## ⚙️ Deterministic Core (`ccr`)

The pipeline spec is executed by your agent. The `ccr` package covers the parts
that need no model:

| Command | Purpose |
|---------|---------|
| `python -m ccr plan .` | Discovery facts and the agent list that would run |
| `python -m ccr record . --out .code-review-cache --skill-dir "$SKILL_DIR"` | Writes one hardened prompt per agent plus `ccr-state.json` |
| `python -m ccr synthesize --in .code-review-cache --out report` | Dedup, mechanical DA checks, roadmap, Markdown/JSON |
| `python -m ccr validate-results --in .code-review-cache` | Malformed-result check over cached agent results |
| `python -m ccr eval` | Scores recorded fixtures against `tests/expected_issues.json` |

Flags are scoped per command, not global. `plan` and `record` accept
`--effort max|min`, `--agents a,b`, and `--max-files N`; `plan` also accepts
`--json`. `record` also accepts `--skill-dir DIR`, the absolute installed skill
directory substituted into every prompt; without it the prompts keep the literal
`<SKILL_DIR>` placeholder. `synthesize` accepts `--agents`, `--baseline FILE`
(a previous baseline JSON object for the tech-debt trend line) and
`--format markdown|json|both` (default `markdown`) but not `--max-files`; its
`--effort` defaults to the value recorded in `ccr-state.json`.
`validate-results` accepts `--agents` and `--json`. `eval` accepts `--json`,
`--fixtures DIR` (default `tests/fixtures/agents`), and `--expected FILE`
(default `tests/expected_issues.json`); both defaults require a source checkout.
`synthesize` refuses to emit a report when too few planned agents returned, but
the gate needs a known planned set from `--agents` or `ccr-state.json`; without
either it warns and skips the gate. Pass `--allow-partial` only when you accept
the missing domains.

## 🚦 Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Success — review completed, fix applied, dry-run finished, or `--version` shown |
| `1` | Review halted mid-pipeline (<75% agents in full mode, <66% in Quick Mode) |
| `1` | Install failed (permission denied, copy error, or path traversal detected) |
| `1` | Post-fix verification failed (lint, typecheck, or test suite regression) |
| `1` | Compliance test failed (one or more SKILL.md assertions not met) |
| `1` | `ccr eval` found expected issues that no fixture reported |
| `1` | `ccr validate-results` found malformed results beyond the synthesize threshold (more than 3 and over 20%) |
| `2` | `ccr` usage error, missing manifest, or invalid target |

## ⚙️ Windows Environment Variables

PowerShell syntax:
```powershell
# Quick Mode
$env:CODE_REVIEW_EFFORT="min"
$env:CODE_REVIEW_TIMEOUT_SEC="120"

# Filter to critical/high only
$env:CODE_REVIEW_FILTER="critical-high"

# Run the review
/complete-codebase-review src/

# Unset when done
Remove-Item env:CODE_REVIEW_EFFORT
```

CMD syntax:
```cmd
set CODE_REVIEW_EFFORT=min
set CODE_REVIEW_TIMEOUT_SEC=120
/complete-codebase-review src/
```

## 🔧 Troubleshooting

**Review hangs or takes too long:**
- Increase `CODE_REVIEW_TIMEOUT_SEC` (default 900s). Try 1800 for large codebases.
- Use Quick Mode (`CODE_REVIEW_EFFORT=min`) for a rapid surface scan.

**Specialist agents time out:**
- Reduce scope with `CODE_REVIEW_MAX_FILES=<N>`.
- Use Quick Mode which runs only 3 core agents with 120s timeout.
- Filter to critical/high findings with `CODE_REVIEW_FILTER=critical-high`.

**Installation fails:**
- Use `--dry-run` first to verify paths: `python install.py --dry-run`.
- On Linux, check `XDG_CONFIG_HOME` if agent configs are in a non-standard location.
- **Windows Python PATH race**: If `python --version` shows an unexpected
  version (e.g. Windows Store stub), run `Get-Command python.exe` to see
  which Python resolves first. Use the full path or adjust `$env:PATH`.

**Cache corruption or stale reports:**
- Delete `.code-review-cache/` and re-run: `rm -rf .code-review-cache/`
- On Windows: `Remove-Item -Recurse -Force .code-review-cache`

**gh CLI auth failures (Phase 5):**
- Run `gh auth status` to verify authentication.
- If not authenticated: `gh auth login` and grant repo access.
- Phase 5 PR creation and review loops require `gh` with push access to the remote.

**Permission denied on install target:**
- On Unix: ensure your user has write access to `~/.claude/skills/`.
- On Windows: run the terminal as administrator if installing to system-level paths.
- Use `--target` to install to a user-writable directory.

## 🤖 CI Integration

```yaml
# .github/workflows/review.yml
name: Codebase Review
on: [push, pull_request]
jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run compliance tests
        run: python tests/compliance_test.py
      - name: Run unit tests
        run: python -m unittest discover -s tests -p "test_*.py" -v
```

## 📖 Usage Example

```bash
# Standard comprehensive review
/complete-codebase-review src/

# Quick mode review
export CODE_REVIEW_EFFORT=min
/complete-codebase-review src/

# Dry-run install first
python install.py --dry-run

# Show version
python install.py --version

# Check the installer for accidental corruption
python install.py --self-verify
```

`--self-verify` checks `install.py` against the SHA-256 recorded in
`install.py.sha256`. This detects corruption, not tampering: anyone who can
edit `install.py` can also regenerate the checksum. Verify release hashes
from the GitHub release page for authenticity.
