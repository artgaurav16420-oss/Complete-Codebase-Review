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

    def test_coverage_pins_split_at_python_311(self):
        # coverage 7.17 raised its floor to Python 3.11, so one pin scoped
        # only at 3.10 strands every leg on an old release: a bump to a
        # 3.11+ release under that marker fails pip install on the 3.10
        # leg. The 3.11+ leg takes a 7.17+ pin and 3.10 keeps its own pin
        # on the last line that installs there (7.16.x).
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        match = TEST_EXTRA.search(text)
        self.assertIsNotNone(match, "no `test = [...]` extra in pyproject.toml")
        pins = [
            line for line in match.group(1).splitlines()
            if COVERAGE_PIN.search(line) and not line.strip().startswith("#")
        ]

        def version_of(line):
            found = re.search(r"coverage==([0-9]+(?:\.[0-9]+)*)", line)
            self.assertIsNotNone(found, line)
            return tuple(int(part) for part in found.group(1).split("."))

        for line in pins:
            marker = line.split(";", 1)[1] if ";" in line else ""
            if re.search(r">=\s*['\"]3\.11", marker):
                with self.subTest(line=line.strip()):
                    self.assertGreaterEqual(version_of(line), (7, 17, 0))
            if re.search(r"['\"]3\.10['\"]", marker) and re.search(
                    r"<\s*['\"]3\.11", marker):
                with self.subTest(line=line.strip()):
                    version = version_of(line)
                    self.assertGreaterEqual(version, (7, 16, 0))
                    # 7.17+ requires Python 3.11: a pin at or past it
                    # under a 3.10 marker fails the 3.10 pip install.
                    self.assertLess(version, (7, 17, 0))
        markers = [
            line.split(";", 1)[1] if ";" in line else "" for line in pins
        ]
        self.assertTrue(
            any(re.search(r">=\s*['\"]3\.11", marker) for marker in markers),
            "no coverage pin scoped to Python >= 3.11",
        )
        self.assertTrue(
            any(
                re.search(r"['\"]3\.10['\"]", marker)
                and re.search(r"<\s*['\"]3\.11", marker)
                for marker in markers
            ),
            "no coverage pin scoped to Python 3.10 only",
        )


class TestTestSubprocessTimeouts(unittest.TestCase):
    """Every subprocess.run in the test suite carries an explicit timeout.

    A hung child otherwise blocks the leg until the CI job timeout ends
    it, with no indication of which test hung. The dummy_repo fixture is
    excluded: it deliberately contains the vulnerable patterns the
    pipeline must keep finding.
    """

    def test_every_subprocess_run_has_a_timeout(self):
        import ast

        tests_dir = ROOT / "tests"
        missing = []
        for path in sorted(tests_dir.rglob("*.py")):
            if "dummy_repo" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            # Names bound to the subprocess module or its run/Popen,
            # honouring aliases, so `import subprocess as sp` or
            # `from subprocess import run` cannot evade the guard.
            modules = set()
            runs = set()
            popens = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "subprocess":
                            modules.add(alias.asname or "subprocess")
                elif (
                        isinstance(node, ast.ImportFrom)
                        and node.module == "subprocess"):
                    for alias in node.names:
                        if alias.name == "run":
                            runs.add(alias.asname or "run")
                        elif alias.name == "Popen":
                            popens.add(alias.asname or "Popen")
                        elif alias.name == "*":
                            # A star import binds both names directly.
                            runs.add("run")
                            popens.add("Popen")
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                is_module_call = (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id in modules
                )
                if is_module_call and func.attr == "Popen":
                    missing.append(
                        "%s:%d Popen has no timeout" % (
                            path.relative_to(ROOT), node.lineno)
                    )
                elif isinstance(func, ast.Name) and func.id in popens:
                    missing.append(
                        "%s:%d Popen has no timeout" % (
                            path.relative_to(ROOT), node.lineno)
                    )
                elif (
                        (is_module_call and func.attr == "run")
                        or (isinstance(func, ast.Name) and func.id in runs)):
                    timeout_kw = next(
                        (keyword for keyword in node.keywords
                         if keyword.arg == "timeout"),
                        None,
                    )
                    # timeout=None waits forever, which is exactly what
                    # this guard exists to forbid, so a literal None
                    # counts as no timeout at all.
                    if timeout_kw is None or (
                            isinstance(timeout_kw.value, ast.Constant)
                            and timeout_kw.value.value is None):
                        missing.append(
                            "%s:%d" % (
                                path.relative_to(ROOT), node.lineno)
                        )
        self.assertEqual(missing, [])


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
