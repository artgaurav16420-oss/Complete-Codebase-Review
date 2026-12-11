"""Guards for the repository's own gates.

A gate that exists only as configuration has no test behind it: deleting one
line removes the gate while the suite stays green. These tests read the config
and the workflows and assert the rules the project relies on.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"

STEP_START = re.compile(r"(?m)^      - ")
SKIP_LINE = re.compile(
    r"(?m)^\s+(?:if:\s*(?:false|\$\{\{\s*false\s*\}\})\s*$"
    r"|continue-on-error:\s*true\s*$)"
)


def step_is_skipped(block):
    """Return True when a step is disabled or allowed to fail."""
    return bool(SKIP_LINE.search(block))


def step_blocks(text):
    """Return the text of each workflow step, split at its list marker."""
    starts = [match.start() for match in STEP_START.finditer(text)]
    starts.append(len(text))
    return [text[first:last] for first, last in zip(starts, starts[1:])]


def workflow_jobs(text):
    """Yield (job name, block text) for every job in a workflow file."""
    lines = text.splitlines(True)
    starts = [
        index for index, line in enumerate(lines)
        if line.startswith("  ") and not line.startswith("   ")
        and line.rstrip().endswith(":")
    ]
    for pos, start in enumerate(starts):
        end = starts[pos + 1] if pos + 1 < len(starts) else len(lines)
        yield lines[start].strip()[:-1], "".join(lines[start:end])


def _matrix(block):
    """Return (os list, python list, exclude pairs) from a job block.

    A missing os or python list returns None, not "": two workflows that
    both stopped declaring their matrix would otherwise compare equal and
    the parity check would pass while matrix coverage silently shrank.
    """
    oses = re.search(r"(?m)^\s+os:\s*\[(.*?)\]\s*$", block)
    pythons = re.search(
        r"(?m)^\s+python-version:\s*\[(.*?)\]\s*$", block
    )
    pairs = re.findall(
        r"(?ms)^\s+- os:\s*(\S+)\s*\n\s+python-version:\s*'([^']+)'",
        block,
    )
    return (
        oses.group(1) if oses else None,
        pythons.group(1) if pythons else None,
        tuple(pairs),
    )


class TestTotalCoverageGate(unittest.TestCase):
    """.coveragerc is the only place the 85% total gate lives."""

    def test_coveragerc_keeps_the_total_gate_at_85(self):
        text = (ROOT / ".coveragerc").read_text(encoding="utf-8")
        match = re.search(r"(?m)^fail_under\s*=\s*(\d+)\s*$", text)
        self.assertIsNotNone(match, "no fail_under in .coveragerc")
        self.assertEqual(int(match.group(1)), 85)

    def test_ci_runs_the_coverage_report_that_enforces_it(self):
        # Match the step's run line, not the words anywhere in the file: a
        # comment or a no-op echo carrying "coverage report" would satisfy
        # a substring check while the gate never ran. A disabled or
        # tolerated step is the same as a deleted one, so the step itself
        # must not carry a skip either.
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        steps = [
            block for block in step_blocks(text)
            if re.search(
                r"(?m)^\s+run:\s*python -m coverage report\s*$", block
            )
        ]
        self.assertEqual(len(steps), 1, "coverage report step not unique")
        self.assertFalse(
            step_is_skipped(steps[0]), "coverage report step is skipped"
        )

    def test_ci_and_release_run_the_per_file_coverage_floor(self):
        # The 80% per-module floor (tools/coverage_floor.py) is a second
        # gate beside the 85% total above. Nothing guarded its wiring: the
        # floor function has unit tests, but deleting the step that runs it
        # left the suite green while CI stopped enforcing the floor.
        for filename in ("ci.yml", "release.yml"):
            text = (WORKFLOWS / filename).read_text(encoding="utf-8")
            # The step runs a multi-line block, so the invocation sits on
            # its own line under `run: |`, not on the run line itself.
            # Both forms must invoke python: `run: echo coverage_floor.py`
            # names the script without ever running the floor.
            steps = [
                block for block in step_blocks(text)
                if re.search(
                    r"(?m)^\s+run:\s*python\b[^\n]*coverage_floor\.py"
                    r"|^\s+python\b[^\n]*coverage_floor\.py", block)
            ]
            with self.subTest(file=filename):
                self.assertTrue(
                    steps, "no per-file coverage floor step in " + filename
                )
                for step in steps:
                    self.assertFalse(
                        step_is_skipped(step),
                        "per-file coverage floor step is skipped",
                    )

    def test_windows_runner_runs_the_coverage_gates(self):
        # Test-Windows.ps1 is the local `make test-windows` entry point and
        # mirrors test.sh, but it ran a plain unittest discover: the 85%
        # total and 80% per-file gates never executed on that path, so a
        # branch below the floor passed the Windows entry point green.
        text = (ROOT / "tests" / "Test-Windows.ps1").read_text(
            encoding="utf-8"
        )
        # Match an invocation line, not the words anywhere: a Write-Host
        # line merely mentioning coverage would satisfy a substring check
        # while Windows ran no coverage gate at all.
        invocations = {
            "coverage run": r"^\s*python\b[^\n]*\bcoverage run\b",
            "coverage report": r"^\s*python\b[^\n]*\bcoverage report\b",
            "coverage json": r"^\s*python\b[^\n]*\bcoverage json\b",
            "coverage_floor.py": r"^\s*python\b[^\n]*coverage_floor\.py",
        }
        for needle, pattern in invocations.items():
            with self.subTest(needle=needle):
                self.assertTrue(
                    re.search(pattern, text, re.MULTILINE),
                    needle + " is not invoked in Test-Windows.ps1",
                )

    def test_release_test_job_runs_the_suite_once_through_test_sh(self):
        # The release test job ran the drift check, coverage unittest,
        # compliance suites, eval and floor explicitly, then bash test.sh
        # re-ran every one of them inside the same 10-minute timeout.
        # test.sh is the canonical path; the job keeps only the steps
        # test.sh does not do (checkout, setup, install) plus test.sh.
        text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
        jobs = dict(workflow_jobs(text))
        self.assertIn("test", jobs, "no test job in release.yml")
        block = jobs["test"]
        self.assertIn("bash test.sh", block)
        for needle in (
            "tools/generate.py --check", "coverage run",
            "compliance_test.py", "coverage_floor.py", "ccr eval",
        ):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, block)

    def test_each_skip_form_is_recognised(self):
        # GitHub accepts the bare and the expression form of a false
        # condition, and a tolerated step never fails the job either.
        body = "- name: x\n  run: python -m coverage report\n"
        for line in ("if: false", "if: ${{ false }}",
                     "continue-on-error: true"):
            self.assertTrue(step_is_skipped(body + "  " + line + "\n"), line)
        self.assertFalse(step_is_skipped(body))


ENV_LITERAL = re.compile(r"\$\{(CODE_REVIEW_[A-Z0-9_]+)(?::-[^}]*)?\}")
LITERAL_DOCS = (
    "SKILL.md", "orchestrator-rules.md", "help.md", "AGENTS.md",
)


class TestShippedEnvLiterals(unittest.TestCase):
    """Every ${CODE_REVIEW_...} in a shipped doc names a manifest variable.

    `ccr plan` follows the manifest when a variable is renamed, but a prompt
    can only carry a literal. A rename that left the literal behind would
    read the wrong variable and wait on its default, so the drift fails here.
    """

    def test_every_literal_names_a_manifest_variable(self):
        manifest = json.loads(
            (ROOT / "ccr" / "pipeline.json").read_text(encoding="utf-8")
        )
        names = {entry["name"] for entry in manifest["env_vars"]}
        for filename in LITERAL_DOCS:
            text = (ROOT / filename).read_text(encoding="utf-8")
            unknown = sorted(set(ENV_LITERAL.findall(text)) - names)
            self.assertEqual(
                unknown, [], filename + " names an undeclared env var"
            )


class TestMainPushIsNeverReplaced(unittest.TestCase):
    """A main push is the record of what landed and must stay verified."""

    def test_main_push_runs_in_a_group_of_its_own(self):
        # With one pending slot per group, a third main push replaces the
        # queued second, and that commit is never verified. Queueing is
        # tied to the commit instead: GitHub rejects `queue: max` beside
        # `cancel-in-progress: true`, and pull requests need the cancel.
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        group = re.search(r"(?m)^\s+group:\s*(.+)$", text)
        self.assertIsNotNone(group, "no concurrency group in ci.yml")
        expression = group.group(1)
        # sha alone keeps main pushes apart, but it also gives every commit
        # of a pull request its own group, so a superseded PR run is never
        # cancelled. The ref keeps PR runs together and the push arm is
        # what separates main pushes.
        self.assertIn("github.ref", expression)
        self.assertIn("github.sha", expression)
        self.assertIn("'push'", expression)
        self.assertNotIn("queue:", text)

    def test_pull_requests_still_cancel_their_superseded_runs(self):
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        self.assertIn(
            "cancel-in-progress: ${{ github.event_name == 'pull_request' }}",
            text,
        )


SETUPTOOLS_PIN = re.compile(r"setuptools==([0-9][0-9A-Za-z.]*)")
FLOOR = (83, 0, 0)


def _version_tuple(version):
    """Return a dotted-numeric version as ints, or None for anything else."""
    parts = version.strip(".").split(".")
    if not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def setuptools_pins(requires):
    """Return (version, exempt) for every setuptools pin.

    ``exempt`` marks the ``python_version < '3.10'`` pin: 83.0.0 is the
    first fixed release and it needs Python 3.10, so that pin keeps the last
    release that installs on 3.9.
    """
    pins = []
    for line in requires.splitlines():
        match = SETUPTOOLS_PIN.search(line)
        if not match:
            continue
        marker = line.split(";", 1)[1] if ";" in line else ""
        exempt = bool(re.search(r"<\s*['\"]?3\.10", marker))
        pins.append((match.group(1), exempt))
    return pins


def setuptools_floor_failures(requires):
    """Return 3.10+ pins below the CVE-2026-59890 floor.

    Each pin is checked against its own marker: a max() across the list
    still passes when a swapped pair puts the fixed pin on 3.9 and the
    vulnerable one on 3.10+. A pre-release such as 83.0.0rc1 is not the
    stable fixed release, so it fails as well.
    """
    failures = []
    for version, exempt in setuptools_pins(requires):
        if exempt:
            continue
        parsed = _version_tuple(version)
        if parsed is None or parsed < FLOOR:
            failures.append(version)
    return failures


class TestBuildBackendFloor(unittest.TestCase):
    """The CVE floor in [build-system] must be a rule, not a comment."""

    def test_setuptools_floor_for_310_plus(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        block = re.search(
            r"(?ms)^\[build-system\].*?^requires\s*=\s*\[(.*?)^\]", text
        )
        self.assertIsNotNone(block, "no [build-system] requires list")
        pins = setuptools_pins(block.group(1))
        self.assertTrue(pins, "no exact setuptools pin in [build-system]")
        # The 3.9 exemption alone must not satisfy the gate: without a pin
        # for 3.10+ the check has nothing vulnerable to inspect.
        self.assertTrue(
            any(not exempt for _version, exempt in pins),
            "no setuptools pin for Python >= 3.10",
        )
        self.assertEqual(setuptools_floor_failures(block.group(1)), [])

    def test_sub310_setuptools_pin_stays_on_the_last_39_line(self):
        # 83.0.0 dropped Python 3.9, so the exempt pin must stay below it;
        # 82.0.1 is the last release whose requires_python admits 3.9, so
        # anything older (78.1.1 sat there) runs a needlessly old backend
        # on every 3.9 sdist build.
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        block = re.search(
            r"(?ms)^\[build-system\].*?^requires\s*=\s*\[(.*?)^\]", text
        )
        self.assertIsNotNone(block, "no [build-system] requires list")
        exempt = [
            version for version, is_exempt in setuptools_pins(block.group(1))
            if is_exempt
        ]
        self.assertTrue(exempt, "no setuptools pin for Python < 3.10")
        for version in exempt:
            with self.subTest(version=version):
                parsed = _version_tuple(version)
                self.assertIsNotNone(parsed)
                self.assertGreaterEqual(parsed, (82, 0, 1))
                self.assertLess(parsed, FLOOR)

    def test_a_swapped_pair_is_caught(self):
        swapped = (
            "\"setuptools==84.2.1; python_version < '3.10'\",\n"
            "    \"setuptools==78.1.1; python_version >= '3.10'\""
        )
        self.assertEqual(setuptools_floor_failures(swapped), ["78.1.1"])

    def test_a_prerelease_pin_does_not_meet_the_floor(self):
        require = "\"setuptools==83.0.0rc1; python_version >= '3.10'\""
        self.assertEqual(setuptools_floor_failures(require), ["83.0.0rc1"])


EXACT_PIN = re.compile(r"[A-Za-z0-9._-]+==[0-9]+(?:\.[0-9]+)*")


def toml_strings(text):
    """Return the string literals in a TOML array, either quote style.

    Reading only double-quoted strings would skip a requirement written
    with single quotes, which TOML also allows, and an unpinned one
    written that way would pass the pin check unseen.
    """
    return [
        value for _quote, value in re.findall(r"""(["'])(.+?)\1""", text)
    ]


class TestBuildExtraPins(unittest.TestCase):
    """Every package the publishing job installs is exact-pinned.

    The release job installs ``.[build]`` while holding contents, id-token and
    attestations write, so a floating requirement resolves to code released
    after the pin was reviewed.
    """

    def test_every_build_requirement_is_exact_pinned(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        block = re.search(r"(?ms)^build\s*=\s*\[(.*?)^\]", text)
        self.assertIsNotNone(block, "no build extra")
        requirements = toml_strings(block.group(1))
        self.assertTrue(requirements, "build extra is empty")
        for requirement in requirements:
            name = re.split(r"[\s;]", requirement.strip())[0]
            # fullmatch, not a prefix: `build==1.*` and `build==1.2,<2`
            # both start with an exact version and would slip past search.
            self.assertIsNotNone(
                EXACT_PIN.fullmatch(name),
                requirement + " is not exact-pinned",
            )

    def test_wildcard_and_compound_specifiers_are_rejected(self):
        for name in ("build==1.*", "build==1.2.3,<2", "build>=1.2.3"):
            self.assertIsNone(
                EXACT_PIN.fullmatch(name), name + " was accepted as a pin"
            )

    def test_single_quoted_requirements_are_read(self):
        block = "'requests>=2',\n    'build==1.2.3'"
        self.assertEqual(
            toml_strings(block), ["requests>=2", "build==1.2.3"]
        )


class TestReleaseMatrixParity(unittest.TestCase):
    """release.yml tests the same OS/interpreter pairs as ci.yml.

    The matrix is a hand-copy, so adding an interpreter to CI used to leave
    the release matrix stale and ship a release untested on it.
    """

    def _matrix_for(self, filename, job_name):
        text = (WORKFLOWS / filename).read_text(encoding="utf-8")
        jobs = dict(workflow_jobs(text))
        self.assertIn(job_name, jobs, "no " + job_name + " job")
        matrix = _matrix(jobs[job_name])
        self.assertIsNotNone(matrix[0], "no os list in " + filename)
        self.assertIsNotNone(
            matrix[1], "no python-version list in " + filename
        )
        return matrix

    def test_missing_matrix_fields_are_not_parity(self):
        block = "    runs-on: ubuntu-latest\n"
        oses, pythons, _pairs = _matrix(block)
        self.assertIsNone(oses)
        self.assertIsNone(pythons)

    def test_os_list_matches(self):
        ci = self._matrix_for("ci.yml", "test")
        release = self._matrix_for("release.yml", "matrix-test")
        self.assertEqual(ci[0].strip(), release[0].strip())

    def test_python_list_matches(self):
        ci = self._matrix_for("ci.yml", "test")
        release = self._matrix_for("release.yml", "matrix-test")
        self.assertEqual(ci[1].strip(), release[1].strip())

    def test_excludes_match(self):
        ci = self._matrix_for("ci.yml", "test")
        release = self._matrix_for("release.yml", "matrix-test")
        self.assertEqual(ci[2], release[2])


class TestReleaseTagFetchIsAuthenticated(unittest.TestCase):
    """verify-tag fetches main without the checkout's stored credentials."""

    def test_the_fetch_names_the_workflow_token(self):
        # persist-credentials: false is deliberate, so the fetch has to
        # carry the token itself. Without it the check works on a public
        # repository and fails on a private one before it validates anything.
        text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
        match = re.search(r"(?ms)^  verify-tag:.*?(?=^  \S)", text)
        self.assertIsNotNone(match, "no verify-tag job")
        job = match.group(0)
        self.assertIn("persist-credentials: false", job)
        self.assertRegex(job, r"GH_TOKEN:\s*\$\{\{\s*github\.token\s*\}\}")
        # The token has to be in the fetch URL itself, not merely named
        # somewhere in the job: a credential that the fetch does not use
        # authenticates nothing.
        self.assertIn(
            '"https://x-access-token:${GH_TOKEN}@github.com/'
            '${GITHUB_REPOSITORY}.git"',
            job,
        )


if __name__ == "__main__":
    unittest.main()
