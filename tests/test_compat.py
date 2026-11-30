"""Python 3.9 compatibility guards.

CI runs 3.9-3.15. A 3.10-only API slipped through once
(`Path.write_text(newline=...)`), so the production tree is scanned.
"""

import re
import tempfile
import unittest
from pathlib import Path

from ccr.fileio import write_text

ROOT = Path(__file__).resolve().parent.parent
PRODUCTION = [ROOT / "install.py", ROOT / "tools" / "generate.py"]
PRODUCTION.extend(sorted((ROOT / "ccr").glob("*.py")))

WRITE_NEWLINE = re.compile(
    r"\.write_text\((?:[^()]|\([^()]*\))*?newline\s*=", re.DOTALL
)
BANNED = [
    "itertools.pairwise",
    "bit_count(",
    "import tomllib",
    "datetime.UTC",
]


class TestWriteTextHelper(unittest.TestCase):
    """The helper writes exact bytes on every supported version."""

    def test_lf(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.txt"
            write_text(path, "a\nb\n")
            self.assertEqual(path.read_bytes(), b"a\nb\n")

    def test_crlf(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.txt"
            write_text(path, "a\nb\n", newline="\r\n")
            self.assertEqual(path.read_bytes(), b"a\r\nb\r\n")


class TestNo310Apis(unittest.TestCase):
    """Production code must run on Python 3.9."""

    def _text(self, path):
        return path.read_text(encoding="utf-8")

    def test_no_write_text_newline(self):
        for path in PRODUCTION:
            if path.name == "fileio.py":
                continue
            with self.subTest(path=str(path)):
                match = WRITE_NEWLINE.search(self._text(path))
                self.assertIsNone(
                    match,
                    "Path.write_text(newline=) is 3.10+; use ccr.fileio.write_text",
                )

    def test_no_310_stdlib_apis(self):
        for path in PRODUCTION:
            text = self._text(path)
            for needle in BANNED:
                with self.subTest(path=str(path), api=needle):
                    self.assertNotIn(needle, text)


COVERAGE_PIN = re.compile(r"coverage==")
TEST_EXTRA = re.compile(r"^test = \[(.*?)^\]", re.DOTALL | re.MULTILINE)
PACKAGE_PIN = re.compile(
    r"[A-Za-z0-9_.-]+\s*(?:===|==|~=|>=|<=|!=|>|<)\s*[0-9]"
)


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


class TestReleaseWorkflowSteps(unittest.TestCase):
    """A step name repeats only when a step was pasted in twice.

    The duplicate runs the same work twice and, for an install step, hides
    that one of the two was meant to be an edit of the other.
    """

    def test_no_step_name_repeats_within_a_job(self):
        text = (ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )
        for job, block in workflow_jobs(text):
            names = [
                match.group(1) for match in
                (STEP_NAME.match(line) for line in block.splitlines())
                if match
            ]
            dupes = sorted({name for name in names if names.count(name) > 1})
            with self.subTest(job=job):
                self.assertEqual(dupes, [])


class TestCoveragePinScoping(unittest.TestCase):
    """coverage is pinned once, in pyproject.toml, and scoped by interpreter.

    Both workflows install the `test` extra, and the matrix runs 3.9; coverage
    7.14 and later require Python 3.10, so an unscoped pin fails to install on
    the 3.9 leg and blocks the run before any test executes.
    """

    def test_test_extra_coverage_pins_are_scoped_to_an_interpreter(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        match = TEST_EXTRA.search(text)
        self.assertIsNotNone(match, "no `test = [...]` extra in pyproject.toml")
        pins = [
            line for line in match.group(1).splitlines()
            if COVERAGE_PIN.search(line) and not line.strip().startswith("#")
        ]
        self.assertTrue(pins)
        for line in pins:
            with self.subTest(line=line.strip()):
                self.assertIn("python_version", line)


class TestThirdPartyPinsLiveInPyproject(unittest.TestCase):
    """A version string inside a workflow is invisible to Dependabot.

    The pip ecosystem only parses manifests (pyproject.toml and requirements
    files), so the workflows install the extras by name and every package pin
    lives in pyproject.toml, where Dependabot can see and bump it.
    """

    def test_no_workflow_pins_a_package_version(self):
        workflows = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
        self.assertTrue(workflows)
        for path in workflows:
            lines = path.read_text(encoding="utf-8").splitlines()
            for number, line in enumerate(lines, 1):
                if line.lstrip().startswith("#"):
                    continue
                with self.subTest(file=path.name, line=number, text=line.strip()):
                    self.assertIsNone(
                        PACKAGE_PIN.search(line),
                        "move the pin to pyproject.toml and install the extra",
                    )

    def test_guard_matches_range_pins_too(self):
        # The line this guard replaced was a range pin: a range is still a
        # version string Dependabot cannot see inside a workflow.
        self.assertIsNotNone(
            PACKAGE_PIN.search("python -m pip install 'coverage>=7.0,<8'")
        )
        self.assertIsNotNone(PACKAGE_PIN.search("coverage~=7"))
        # An expression comparing a matrix value is not a package pin.
        self.assertIsNone(PACKAGE_PIN.search("if: runner.os == 'Windows'"))


if __name__ == "__main__":
    unittest.main()
