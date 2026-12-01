"""Guards for the repository's own gates.

A gate that exists only as configuration has no test behind it: deleting one
line removes the gate while the suite stays green. These tests read the config
and the workflows and assert the rules the project relies on.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"

STEP_NAME = re.compile(r"^\s+- name: (.+)$")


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
    """Return (os list, python list, exclude pairs) from a job block."""
    oses = re.search(r"(?m)^\s+os:\s*\[(.*?)\]\s*$", block)
    pythons = re.search(
        r"(?m)^\s+python-version:\s*\[(.*?)\]\s*$", block
    )
    pairs = re.findall(
        r"(?ms)^\s+- os:\s*(\S+)\s*\n\s+python-version:\s*'([^']+)'",
        block,
    )
    return (
        oses.group(1) if oses else "",
        pythons.group(1) if pythons else "",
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
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("coverage report", text)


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
        self.assertIn("github.sha", group.group(1))
        self.assertNotIn("queue:", text)

    def test_pull_requests_still_cancel_their_superseded_runs(self):
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        self.assertIn(
            "cancel-in-progress: ${{ github.event_name == 'pull_request' }}",
            text,
        )


class TestBuildBackendFloor(unittest.TestCase):
    """The CVE floor in [build-system] must be a rule, not a comment."""

    def test_setuptools_floor_for_310_plus(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        block = re.search(
            r"(?ms)^\[build-system\].*?^requires\s*=\s*\[(.*?)^\]", text
        )
        self.assertIsNotNone(block, "no [build-system] requires list")
        pins = re.findall(
            r"setuptools==([0-9][0-9.]*)", block.group(1)
        )
        self.assertTrue(pins, "no exact setuptools pin in [build-system]")
        versions = [tuple(int(part) for part in pin.split(".")) for pin in pins]
        # CVE-2026-59890 is fixed in 83.0.0, the floor the range used to state.
        self.assertGreaterEqual(max(versions), (83, 0, 0))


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
        requirements = re.findall(r'"([^"]+)"', block.group(1))
        self.assertTrue(requirements, "build extra is empty")
        for requirement in requirements:
            name = re.split(r"[\s;]", requirement.strip())[0]
            self.assertRegex(
                name, r"^[A-Za-z0-9._-]+==[0-9]",
                requirement + " is not exact-pinned",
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
        return _matrix(jobs[job_name])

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


if __name__ == "__main__":
    unittest.main()
