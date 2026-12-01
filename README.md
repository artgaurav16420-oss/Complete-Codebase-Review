<div align="center">

# Complete Codebase Review

### AI-powered holistic codebase audit — 14 specialist agents, 94% verified precision on the [Organizer benchmark](tests/fixtures/organizer/README.md), no code changes without your approval.

[![CI](https://github.com/artgaurav16420-oss/Complete-Codebase-Review/actions/workflows/ci.yml/badge.svg)](https://github.com/artgaurav16420-oss/Complete-Codebase-Review/actions)
[![Security](https://img.shields.io/badge/Security-Policy-purple)](SECURITY.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue)](https://www.python.org)
[![Windows](https://img.shields.io/badge/Windows-supported-success)](https://github.com/artgaurav16420-oss/Complete-Codebase-Review)
[![macOS](https://img.shields.io/badge/macOS-supported-success)](https://github.com/artgaurav16420-oss/Complete-Codebase-Review)
[![Linux](https://img.shields.io/badge/Linux-supported-success)](https://github.com/artgaurav16420-oss/Complete-Codebase-Review)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](http://makeapullrequest.com)
[![Maintained](https://img.shields.io/badge/Maintained%3F-yes-green.svg)](https://github.com/artgaurav16420-oss/Complete-Codebase-Review/graphs/commit-activity)

```mermaid
flowchart TB
    subgraph Phase1[Phase 1: Discovery]
        A1[Map Codebase] --> A2[Environment Check]
        A2 --> A3[Identify Dimensions]
        A3 --> A4[Write Manifest]
    end
    subgraph Phase2[Phase 2: Parallel Analysis]
        B1[Spawn 14 Agents] --> B2[Architecture]
        B1 --> B3[Security]
        B1 --> B4[Code Quality]
        B1 --> B5[Tech Debt]
        B1 --> B6[Test Health]
        B1 --> B7[... 9 more agents]
    end
    subgraph Phase3[Phase 3: Synthesis + Roadmap]
        C1[Deduplicate] --> C2[Normalize Severity]
        C2 --> C3[Devil's Advocate]
        C3 --> C4[Roadmap]
    end
    subgraph Phase4[Phase 4: Fix Plan]
        D1[Generate Tasks] --> D2{User Approval}
        D2 -->|Task IDs| D3[Apply Fixes]
        D2 -->|Skip| D4[Exit]
        D3 --> D5[Post-Fix Verification]
    end
    subgraph Phase5[Phase 5: Independent Review & PR]
        E1[Spawn Reviewer] --> E2[Apply Corrections]
        E2 --> E3[Full Test Suite]
        E3 --> E4[Create PR]
        E4 --> E5[Run Review on PR]
        E5 --> E6{Fix PR Comments?}
        E6 -->|User approves| E7[Push Fixes]
        E7 --> E8[Re-test]
        E6 -->|Skip| E8
        E8 --> E9[Final Report]
    end
    Phase1 --> Phase2
    Phase2 --> Phase3
    Phase3 --> Phase4
    Phase4 --> Phase5
```

</div>

---

## ✨ Features

<table>
<tr>
<td width="50%">

### 🔍 Deep Discovery
Maps languages, frameworks, build systems, entry points, git churn, and config across your entire codebase — cross-platform (Windows, macOS, Linux).

</td>
<td width="50%">

### 🧠 14 Specialist Agents
Architecture, Security, Code Quality, Tech Debt, Test Health, Dependencies, Documentation, Build & CI, Performance, Database, UI/UX, DevOps, Standards, Process Quality — in parallel.

</td>
</tr>
<tr>
<td width="50%">

### ✅ Devil's Advocate QA
Every finding is independently challenged, web-verified, and classified (CONFIRMED / PLAUSIBLE / QUESTIONABLE / REJECTED). On the [Organizer benchmark](tests/fixtures/organizer/README.md), 17 of 18 findings were verified, with the known false positive recorded as text under `known_false_positives` in `expected.json` (its tag is deliberately excluded, so the FP stays unclaimed).

</td>
<td width="50%">

### 📈 Trend Tracking
Saves baseline snapshots across sessions. Track health score, tech debt, and critical issue counts over time.

</td>
</tr>
<tr>
<td width="50%">

### 🔒 Read-Only Safe
No code modifications during Phases 1-3. Phase 4 fix plan waits for your explicit approval — task by task or "all".

</td>
<td width="50%">

### 🌍 Cross-Platform
Works identically on Windows PowerShell and Unix bash. Auto-detects OS, uses platform-native commands.

</td>
</tr>
</table>

### How It Compares

| Criterion | Manual Review | Single-Agent Audit | Complete Codebase Review |
|-----------|--------------|-------------------|------------------------|
| Coverage | Inconsistent | Single domain | 14 domains in parallel |
| False positives | High (subjective) | Moderate | Minimal (DA-verified) |
| Quantified tech debt | Guesswork | Rough estimate | Per-finding hour estimates |
| Trend tracking | None | None | Baseline snapshots |
| Fix plan | Manual notes | One-off suggestions | Structured tasks with deps |
| Time for 50K LOC repo | 2-5 days | 15-30 min | 5-15 min |

---

## 📸 Example Output

An abridged sample for a medium-sized web application, in the shape `ccr` renders:

```markdown
# Codebase Health Report - my-web-app/src

## Executive Summary

| Field | Value |
|-------|-------|
| **Overall Health** | RED |
| **Codebase Size** | 312 files, 8 languages, 12 top-level modules |
| **Critical Issues** | 2 |
| **Tech Debt** | 87.5h |
| **Priority Areas** | Security, Architecture, Test Health |

## Per-Domain Scores

| Domain | Score (/10) | Critical | High | Medium | Low |
|--------|-------------|----------|------|--------|-----|
| Architecture | 6.0 | 1 | 2 | 3 | 1 |
| Security | 4.0 | 1 | 3 | 1 | 0 |
| Test Health | 5.0 | 0 | 2 | 2 | 1 |
| **Overall** | 5.0 | 2 | 7 | 6 | 2 |

## Detailed Findings

| Finding | Severity | Domain | Est. Hours | DA Verdict |
|---------|----------|--------|------------|------------|
| Hardcoded DB password | CRITICAL | Security | 2h | CONFIRMED |
| Circular dep: auth→user→notification→auth | CRITICAL | Architecture | 8h | CONFIRMED |
| Test coverage <20% in 3 of 12 modules | HIGH | Test Health | 12h | PLAUSIBLE |
| ... | | | | |
```

Severity counts and the health value follow the renderer's rules: any CRITICAL finding makes the overall health RED. The full report adds the improvement roadmap, tech debt broken down by domain, agent completion status, and the rejected findings.

---

## 🚀 Quick Start

```bash
# Clone the repository (authenticated via git, not raw HTTPS)
git clone --depth 1 https://github.com/artgaurav16420-oss/Complete-Codebase-Review.git
cd Complete-Codebase-Review

# Self-verify script integrity (detects accidental corruption)
python install.py --self-verify

# Install
python install.py

# Run a review
/complete-codebase-review .
```

> **Python command name:** commands in this README use `python`. Where that shim is absent and only `python3` exists (common on Linux and macOS), substitute `python3`.

> **Release-based verification:** For production environments, download the installer from a [tagged release](https://github.com/artgaurav16420-oss/Complete-Codebase-Review/releases) and verify its SHA-256 checksum published alongside the release notes — never rely on a checksum downloaded from the same source as the script. No tag has been cut yet, so the releases page is empty until the first `v*` tag is pushed; until then install from the repository copy.

That's it. You'll get a full health report in 5-15 minutes.

---

## ⚙️ Deterministic Core (`ccr`)

The five-phase spec runs inside your agent. The `ccr` package is the part that
runs anywhere, without an LLM:

| Command | What it does |
|---------|--------------|
| `python -m ccr plan .` | Discovery facts and which agents would run |
| `python -m ccr record . --out .code-review-cache --skill-dir <skill-dir>` | Writes one hardened prompt per agent plus `ccr-state.json` |
| `python -m ccr synthesize --in .code-review-cache --out report` | Normalizes, dedups, applies mechanical DA checks, renders Markdown/JSON |
| `python -m ccr validate-results --in .code-review-cache` | Malformed-result check over cached agent results |
| `python -m ccr eval` | Replays recorded fixtures and scores coverage against `expected_issues.json` (source checkout only) |

`ccr eval` resolves its `--fixtures` and `--expected` defaults relative to the repository, so it runs only from a source checkout. From an installed wheel, pass both paths explicitly.

`--skill-dir` is the absolute path of the installed skill directory. It is
substituted into every agent prompt so each agent can load
`karpathy-guidelines.md`; omitting it leaves the literal `<SKILL_DIR>`
placeholder in the prompt.

`record` / `synthesize` is the integration boundary: the host agent executes
the prompts, and `ccr` never calls a model itself. That keeps the deterministic
half testable in CI. `synthesize` enforces the 75% / 66% completion gate when a
`ccr-state.json` or `--agents` supplies the planned set; without either it warns
and infers the set from the result files. Use `--allow-partial` to override the
gate deliberately.

---

## 📦 Installation

### Recommended: Clone + Self-Verify

```bash
# Clone the repository (authenticated via git)
git clone --depth 1 https://github.com/artgaurav16420-oss/Complete-Codebase-Review.git
cd Complete-Codebase-Review

# Self-verify script integrity (detects accidental corruption)
python install.py --self-verify

# Install to detected agent configs
python install.py
```

The `--self-verify` flag detects accidental corruption of the installer, but does not authenticate the source. For production environments, download from a [tagged release](https://github.com/artgaurav16420-oss/Complete-Codebase-Review/releases) and verify the checksum published alongside the release notes.

### Alternative: Clone Repository

```bash
git clone https://github.com/artgaurav16420-oss/Complete-Codebase-Review.git ~/.claude/skills/complete-codebase-review
```

### Uninstall

```bash
python install.py --uninstall --dry-run   # preview
python install.py --uninstall             # remove from detected configs
```

### Optional: install the CLI

The deterministic core ships as a zero-dependency Python package:

```bash
pipx install .
ccr --version
```

Without installing, every command also works as `python -m ccr ...` from the
repository root.

### Verify Installation

```bash
# Confirm the install target without writing anything (prints the destination)
python install.py --dry-run

# Or run the compliance test suite:
python tests/compliance_test.py
```

---

## 🔧 Configuration

Customize execution with environment variables:

<!-- BEGIN GENERATED: readme-env-vars -->

| Variable | Default | Description |
|----------|---------|-------------|
| `CODE_REVIEW_EFFORT` | `max` | Execution effort. Set to `min` for Quick Mode. |
| `CODE_REVIEW_TIMEOUT_SEC` | `900` | Agent timeout in seconds. |
| `CODE_REVIEW_MAX_FILES` | `(unlimited)` | Max files to scan. |
| `CODE_REVIEW_CACHE_DIR` | `.code-review-cache` | Directory for checkpointing. |
| `CODE_REVIEW_BASELINE` | `ccr-baseline.json` | Baseline JSON file name. |
| `CODE_REVIEW_AGENTS` | `(all applicable)` | Comma-separated agent names to run. Defaults to all 14, filtered by project dimensions. |
| `CODE_REVIEW_STATUS_INTERVAL` | `300` | Minimum seconds between event-driven status log lines ('X/Y agents completed'). Status is emitted on agent result receipt, not on a background timer. |
| `CODE_REVIEW_FILTER` | `all` | Output filter. Set to `critical-high` to show only CRITICAL and HIGH severity findings in the report. |
| `REVIEW_MAX_ITERATIONS` | `3` | Maximum review-fix loop iterations in Phase 5. Set higher for thorough PR quality gates. |
| `CODE_REVIEW_SANITIZE` | `true` | Enable input sanitization for bot comments (Unicode normalization, path validation, shell command stripping). |
| `CODE_REVIEW_AUTO_APPROVE` | `none` | Auto-approve threshold for external loop fixes. `all` = auto-apply everything, `low` = only LOW/MEDIUM, `none` = require approval for all. |
| `CODE_REVIEW_FORMAT` | `markdown` | Output format. `markdown` = human-readable report, `json` = machine-parseable report, `both` = both formats. |

<!-- END GENERATED: readme-env-vars -->

The `ccr` CLI itself reads only `CODE_REVIEW_AGENTS` and
`CODE_REVIEW_TIMEOUT_SEC`; the remaining variables configure the prompt
pipeline that the host agent executes.

See [help.md](help.md) for detailed documentation.

### Quick Mode

```bash
export CODE_REVIEW_EFFORT=min
export CODE_REVIEW_TIMEOUT_SEC=120

/complete-codebase-review .
```

Runs Security, Code Quality, and Architecture agents with a ~10% codebase sample. Ideal for CI pipelines or quick sanity checks.

---

## 🏗 Architecture

The review runs in five phases:

### Phase 1: Discovery
Maps the codebase: languages, frameworks, build systems, directory structure, entry points, git history. Runs an environment check to verify tool availability. Identifies which of the 14 health dimensions apply to this project.

### Phase 2: Parallel Analysis
Spawns up to 14 specialist agents simultaneously. Each agent loads a domain-specific skill, runs methodology-driven analysis, quantifies findings, and web-verifies claims. Agents time out independently — partial results are preserved.

### Phase 3: Synthesis → DA → Roadmap
Deduplicates findings, normalizes severity, and resolves cross-agent
conflicts. The Devil's Advocate agent then independently challenges
every finding, web-verifies claims, and assigns
CONFIRMED/PLAUSIBLE/QUESTIONABLE/REJECTED verdicts. Only after DA
verification does the Roadmap agent prioritize findings by impact
vs. effort across 3 phases.

### Phase 4: Fix Plan
Generates structured fix tasks (T-001, T-002, ...) with effort estimates and dependencies. Presents the plan for your approval — apply specific tasks by ID, apply all, or skip. After fixes, runs post-fix verification (lint, type check, tests).

### Phase 5: Independent Review & PR
An independent agent audits all applied fixes, applies corrections, then enters a local review loop (review → fix → re-review) until clean or max iterations reached. Runs the full test suite, creates a PR, then enters an external review loop where AI bot comments are fetched, fixes applied, and pushed — cycling until the user signals done. Requires [GitHub CLI (`gh`)](https://cli.github.com) for PR creation and review posting.

---

## ⚠️ Known Limitations

- **Phase 2 agents are not testable in isolation** — the pipeline's
  agent spawning logic is a behavioral instruction to an AI orchestrator,
  not executable code. Integration tests validate output schema but
  cannot execute Phase 2 programmatically.
- **Windows Python PATH resolution** — the Windows Store Python stub (WindowsApps\python.exe) can resolve before Anaconda/system Python. If `python --version` shows an unexpected version, use `Get-Command python.exe` to diagnose.
- **Self-review is meta** — running this skill on its own codebase is a recursive audit. Findings about the pipeline itself are accurate but the review time is higher than for a typical project.

## ❓ FAQ

<details>
<summary><b>Does it modify my code?</b></summary>
<b>No.</b> Phases 1-3 are strictly read-only. Phase 4 generates a fix plan and only applies changes after you explicitly approve tasks (by ID or "all").
</details>

<details>
<summary><b>How long does a review take?</b></summary>
For a 50K LOC codebase, expect 5-15 minutes in full mode. Quick Mode (`CODE_REVIEW_EFFORT=min`) completes in 2-5 minutes. Time scales with codebase size and agent count.
</details>

<details>
<summary><b>Can I run specific agents?</b></summary>
Yes. Set `CODE_REVIEW_AGENTS=security,architecture,code-quality` to run only those domains. The full set is filtered by project health dimensions by default.
</details>

<details>
<summary><b>What if an agent fails or times out?</b></summary>
Agents retry once on transient errors. If they exceed the timeout, the review proceeds with partial results and notes the gap. If fewer than 75% of planned agents complete in a full run (66% in Quick Mode), the review halts (insufficient coverage).
</details>

<details>
<summary><b>Does it work on monorepos?</b></summary>
Yes. Cross-platform commands handle any directory structure. Use `CODE_REVIEW_MAX_FILES` to limit scope on very large repositories.
</details>

<details>
<summary><b>Can I integrate this into CI/CD?</b></summary>
Yes, but gate on the report rather than on the exit code. `ccr synthesize` exits 0 once it has written a report, regardless of finding severity, so a clean exit does not mean a clean codebase. Gate CI on the JSON report (`--format json`; the health fields sit under the `report` key, so check `.report.overall_health` or `.report.critical_issues` with `jq`) or on `ccr eval --json`, which exits 1 when expected tags are missing. Run in Quick Mode (`CODE_REVIEW_EFFORT=min`) for fast checks; see the [CI workflow](.github/workflows/ci.yml) for a reference.
</details>

---

## 🤝 Contributing

[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](http://makeapullrequest.com)
[![Conventional Commits](https://img.shields.io/badge/Commits-Conventional-ff69b4.svg)](https://www.conventionalcommits.org)

We welcome contributions of all sizes. Here's how to get started:

1. **Fork** the repo and create a feature branch.
2. **Write tests** for any new functionality. Test suites migrated to Python — see [compliance_test.py](tests/compliance_test.py) and [test_install.py](tests/test_install.py).
3. **Run the test suite**: `python -m unittest discover -s tests -p "test_*.py"`
4. **Submit a PR** with a clear description of the change and any related issue.

### Development

```bash
# Clone and install
git clone https://github.com/artgaurav16420-oss/Complete-Codebase-Review.git
cd Complete-Codebase-Review

# Run compliance tests
python tests/compliance_test.py

# Run the aggregate gate (Unix: unit, compliance, eval, generated-doc drift)
./test.sh
```

### Code of Conduct

This project follows the [Contributor Covenant](https://www.contributor-covenant.org/) code of conduct. Please be respectful and constructive in all interactions.

---

## 📊 Test Suite

| Suite | Command | Coverage |
|-------|---------|----------|
| Python compliance | `python tests/compliance_test.py` | SKILL.md contract checks |
| Review skill compliance | `python tests/review_compliance_test.py` | `skills/review/SKILL.md` contract checks |
| Python unit suite | `python -m unittest discover -s tests -p "test_*.py"` | Seconds on Windows; the suite prints its own count and timing |
| Install tests | `python tests/test_install.py` | Installer: target paths, copy, checksums |
| Uninstall tests | `python tests/test_uninstall.py` | `--uninstall` removal, dry-run, Windows junctions |
| Pipeline core | `python tests/test_pipeline_core.py` | Gates, synthesis, rendering |
| Eval harness | `python -m ccr eval` | Fixture coverage against expected issues (source checkout only) |
| Organizer benchmark | `python -m ccr eval --fixtures tests/fixtures/organizer/agents --expected tests/fixtures/organizer/expected.json` | Real recorded run, 94% verified precision |
| Generated docs | `python tools/generate.py --check` | Manifest/doc drift |
| Bash integration | `./test.sh` | Aggregate gate (Unix only) |
| Windows test | `powershell -ExecutionPolicy Bypass -File tests/Test-Windows.ps1` | End-to-end (Windows) |

`./test.sh` is the aggregate gate on Unix: skill contract checks, generated-doc
drift, `ccr eval`, both compliance suites, and the unit suite under coverage.
The coverage gate is mandatory: when the `coverage` package is missing,
`./test.sh` fails and prints the install line
`python -m pip install '.[test]'`.

---

## 📝 License

MIT. See [LICENSE](LICENSE) for details.

---

<div align="center">

### ⭐ If you find this useful, star the repo — it helps others discover it.

[![GitHub stars](https://img.shields.io/github/stars/artgaurav16420-oss/Complete-Codebase-Review?style=social)](https://github.com/artgaurav16420-oss/Complete-Codebase-Review/stargazers)
[![Follow](https://img.shields.io/github/followers/artgaurav16420-oss?style=social)](https://github.com/artgaurav16420-oss)

Built by **Gaurav**. Powered by AI agents.

</div>
