"""Unit tests for install.py.

T-030 (deferred): Mock-heavy test pattern is a design concern. Would require
significant refactoring to reduce mock coupling — deferred.
"""
import contextlib
import importlib
import io
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock


def _import_install():
    p = str(Path(__file__).resolve().parent.parent)
    old_path = list(sys.path)
    try:
        if p not in sys.path:
            sys.path.insert(0, p)
        module = importlib.import_module("install")
        importlib.reload(module)
        return module
    finally:
        sys.path[:] = old_path


_ARGV_PATCH = ("install.py",)

_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from tests import create_directory_link  # noqa: E402


class _BaseInstallTest(unittest.TestCase):
    def setUp(self):
        self.install = _import_install()
        self.file_patch = patch.object(self.install, "__file__", "/fake/path/install.py")
        self.file_patch.start()

    def tearDown(self):
        self.file_patch.stop()


class _BaseInstallTestWithArgv(_BaseInstallTest):
    def setUp(self):
        super().setUp()
        self.argv_patch = patch("sys.argv", _ARGV_PATCH)
        self.argv_patch.start()

    def tearDown(self):
        self.argv_patch.stop()
        super().tearDown()


class TestReadVersion(_BaseInstallTest):
    """Tests for _read_version()."""

    def test_missing_pyproject_file_raises_runtime_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_dir = Path(tmpdir)
            (project_dir / "install.py").write_text("", encoding="utf-8")
            with patch.object(self.install, "__file__", str(project_dir / "install.py")):
                with self.assertRaisesRegex(RuntimeError, "pyproject.toml not found"):
                    self.install._read_version()

    def test_missing_pyproject_version_raises_runtime_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_dir = Path(tmpdir)
            (project_dir / "install.py").write_text("", encoding="utf-8")
            (project_dir / "pyproject.toml").write_text(
                '[project]\nname = "complete-codebase-review"\n',
                encoding="utf-8",
            )
            with patch.object(self.install, "__file__", str(project_dir / "install.py")):
                with self.assertRaisesRegex(RuntimeError, "version missing"):
                    self.install._read_version()

    def test_read_version_success(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_dir = Path(tmpdir)
            (project_dir / "install.py").write_text("", encoding="utf-8")
            (project_dir / "pyproject.toml").write_text(
                'version = "2.2.0"\n', encoding="utf-8"
            )
            with patch.object(self.install, "__file__", str(project_dir / "install.py")):
                result = self.install._read_version()
            self.assertEqual(result, "2.2.0")


class TestGetTargetDirs(_BaseInstallTest):
    """Per-tool environment rules for get_target_dirs()."""

    def _dirs(self, system, env, home):
        with patch.object(self.install.platform, "system", return_value=system), \
             patch.dict(os.environ, env, clear=True), \
             patch.object(Path, "home", return_value=home):
            return self.install.get_target_dirs()

    def test_returns_dict_with_expected_keys(self):
        dirs = self.install.get_target_dirs()
        expected_keys = {"Claude Code", "OpenCode", "Cursor", "Continue"}
        self.assertEqual(set(dirs.keys()), expected_keys)

    def test_values_are_path_instances(self):
        dirs = self.install.get_target_dirs()
        for name, path in dirs.items():
            with self.subTest(agent=name):
                self.assertIsInstance(path, Path)

    def test_paths_are_under_home(self):
        home = Path.home()
        with patch.object(self.install.platform, "system", return_value="Darwin"):
            dirs = self.install.get_target_dirs()
        expected = {
            "Claude Code": home / ".claude" / "skills",
            "OpenCode": home / ".config" / "opencode" / "skills",
            "Cursor": home / ".cursor" / "skills",
            "Continue": home / ".continue" / "skills",
        }
        self.assertEqual(dirs, expected)

    def test_claude_ignores_xdg_on_linux(self):
        home = Path('/home/user').resolve()
        dirs = self._dirs("Linux", {"XDG_CONFIG_HOME": str(home / ".config")},
                           home)
        self.assertEqual(dirs["Claude Code"], home / ".claude" / "skills")

    def test_claude_config_dir_wins(self):
        home = Path('/home/user').resolve()
        claude = home / "claude-config"
        dirs = self._dirs("Linux", {
            "XDG_CONFIG_HOME": str(home / ".config"),
            "CLAUDE_CONFIG_DIR": str(claude),
        }, home)
        self.assertEqual(dirs["Claude Code"], claude / "skills")

    def test_claude_config_dir_falls_back_when_relative(self):
        home = Path('/home/user').resolve()
        dirs = self._dirs("Linux", {"CLAUDE_CONFIG_DIR": "relative/path"}, home)
        self.assertEqual(dirs["Claude Code"], home / ".claude" / "skills")

    def test_claude_config_dir_falls_back_when_it_is_a_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_file = Path(tmpdir) / "claude-config"
            config_file.write_text("not a directory\n", encoding="utf-8")
            home = Path('/home/user').resolve()
            dirs = self._dirs(
                "Linux", {"CLAUDE_CONFIG_DIR": str(config_file)}, home
            )
        self.assertEqual(dirs["Claude Code"], home / ".claude" / "skills")

    def test_claude_config_dir_falls_back_below_a_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_file = Path(tmpdir) / "claude-config"
            config_file.write_text("not a directory\n", encoding="utf-8")
            home = Path('/home/user').resolve()
            dirs = self._dirs(
                "Linux",
                {"CLAUDE_CONFIG_DIR": str(config_file / "child")},
                home,
            )
        self.assertEqual(dirs["Claude Code"], home / ".claude" / "skills")

    def test_cursor_ignores_xdg_on_linux(self):
        home = Path('/home/user').resolve()
        dirs = self._dirs("Linux", {"XDG_CONFIG_HOME": str(home / ".config")},
                           home)
        self.assertEqual(dirs["Cursor"], home / ".cursor" / "skills")

    def test_cursor_config_home_is_ignored(self):
        home = Path('/home/user').resolve()
        cursor = home / "cursor-config"
        dirs = self._dirs("Linux", {"CURSOR_CONFIG_HOME": str(cursor)}, home)
        self.assertEqual(dirs["Cursor"], home / ".cursor" / "skills")

    def test_opencode_uses_xdg_on_linux(self):
        home = Path('/home/user').resolve()
        xdg = home / ".config"
        dirs = self._dirs("Linux", {"XDG_CONFIG_HOME": str(xdg)}, home)
        self.assertEqual(dirs["OpenCode"], xdg / "opencode" / "skills")

    def test_opencode_uses_config_dir_when_xdg_unset_on_linux(self):
        home = Path('/home/user').resolve()
        dirs = self._dirs("Linux", {}, home)
        self.assertEqual(dirs["OpenCode"], home / ".config" / "opencode" / "skills")

    def test_opencode_home_is_ignored(self):
        home = Path('/home/user').resolve()
        opencode = home / "opencode-config"
        dirs = self._dirs("Linux", {
            "XDG_CONFIG_HOME": str(home / ".config"),
            "OPENCODE_HOME": str(opencode),
        }, home)
        self.assertEqual(
            dirs["OpenCode"], home / ".config" / "opencode" / "skills"
        )

    def test_opencode_home_is_ignored_without_xdg(self):
        home = Path('/home/user').resolve()
        opencode = home / "opencode-config"
        dirs = self._dirs("Linux", {"OPENCODE_HOME": str(opencode)}, home)
        self.assertEqual(
            dirs["OpenCode"], home / ".config" / "opencode" / "skills"
        )

    def test_opencode_ignores_xdg_on_non_linux(self):
        home = Path('/home/user').resolve()
        dirs = self._dirs(
            "Darwin", {"XDG_CONFIG_HOME": str(home / "xdg")}, home
        )
        self.assertEqual(
            dirs["OpenCode"], home / ".config" / "opencode" / "skills"
        )

    def test_continue_uses_home_by_default(self):
        home = Path('/home/user').resolve()
        dirs = self._dirs("Linux", {}, home)
        self.assertEqual(dirs["Continue"], home / ".continue" / "skills")

    def test_continue_global_dir_wins(self):
        home = Path('/home/user').resolve()
        continue_dir = home / "continue-config"
        dirs = self._dirs(
            "Linux", {"CONTINUE_GLOBAL_DIR": str(continue_dir)}, home
        )
        self.assertEqual(dirs["Continue"], continue_dir / "skills")
        # A directory override that names a file falls back like any other.
        with tempfile.TemporaryDirectory() as tmpdir:
            config_file = Path(tmpdir) / "config.json"
            config_file.write_text("{}\n", encoding="utf-8")
            dirs = self._dirs(
                "Linux", {"CONTINUE_GLOBAL_DIR": str(config_file)}, home
            )
        self.assertEqual(dirs["Continue"], home / ".continue" / "skills")

    def test_continue_config_path_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            # Keep the path missing: an existing file would be rejected by
            # the generic file guard, masking a regression that starts
            # reading CONTINUE_CONFIG_PATH as a directory again.
            config_file = Path(tmpdir) / "config.json"
            home = Path('/home/user').resolve()
            dirs = self._dirs(
                "Linux", {"CONTINUE_CONFIG_PATH": str(config_file)}, home
            )
        self.assertEqual(dirs["Continue"], home / ".continue" / "skills")
        for path in dirs.values():
            self.assertNotIn("config.json", path.as_posix())

    def test_windows_uses_expected_default_paths(self):
        home = Path.home()
        dirs = self._dirs("Windows", {}, home)
        self.assertEqual(dirs["Claude Code"], home / ".claude" / "skills")
        self.assertEqual(
            dirs["OpenCode"], home / ".config" / "opencode" / "skills"
        )
        self.assertEqual(dirs["Cursor"], home / ".cursor" / "skills")
        self.assertEqual(dirs["Continue"], home / ".continue" / "skills")


class TestCopySkill(_BaseInstallTest):
    """Tests for copy_skill()."""

    def _make_src(self, tmpdir, extra_files=None):
        src = Path(tmpdir) / "src"
        src.mkdir()
        (src / "SKILL.md").write_text("name: test-skill")
        (src / "README.md").write_text("# Test")
        if extra_files:
            for name, content in extra_files.items():
                p = src / name
                if content is None:
                    p.mkdir(parents=True, exist_ok=True)
                else:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(content)
        return src

    def test_creates_dest_dir_when_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            result = self.install.copy_skill(src, dest)
            self.assertEqual(result, dest / "complete-codebase-review")
            self.assertTrue(result.exists())
            self.assertTrue((result / "SKILL.md").exists())

    def test_copies_generated_version_module(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir, {
                "ccr/_version.py": '__version__ = "1.2.3"\n',
            })
            dest = Path(tmpdir) / "dest"
            installed = self.install.copy_skill(src, dest)
            self.assertEqual(
                (installed / "ccr" / "_version.py").read_text(
                    encoding="utf-8"
                ),
                '__version__ = "1.2.3"\n',
            )

    def test_reports_credential_exclusions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir, {
                "helpers/secret-handling.md": "secret",
                "install.py": "print('x')",
            })
            dest = Path(tmpdir) / "dest"
            buffer = io.StringIO()
            with patch("sys.stdout", buffer):
                installed = self.install.copy_skill(src, dest)
            self.assertTrue((installed / "SKILL.md").exists())
            self.assertFalse(
                (installed / "helpers" / "secret-handling.md").exists()
            )
            output = buffer.getvalue()
        self.assertIn(
            "[INFO] excluded (credential-like): "
            "helpers/secret-handling.md",
            output,
        )
        self.assertNotIn("excluded (credential-like): install.py", output)

    def test_refuses_a_target_swapped_for_a_link_after_the_sweep(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            elsewhere = Path(tmpdir) / "elsewhere"
            elsewhere.mkdir()
            # The swap needs a link. A host that cannot create one skips the
            # test instead of failing it.
            probe = Path(tmpdir) / "probe"
            try:
                create_directory_link(probe, elsewhere)
            except OSError as exc:
                self.skipTest("cannot create a directory link: " + str(exc))
            self.install._remove_link_like(probe)
            real_sweep = self.install._sweep_leftovers

            def sweep_then_swap(target, *args, **kwargs):
                result = real_sweep(target, *args, **kwargs)
                # Another writer swaps the directory for a link between the
                # guard and the copy.
                target.rmdir()
                create_directory_link(target, elsewhere)
                return result

            with patch.object(
                    self.install, "_sweep_leftovers", sweep_then_swap):
                with patch.object(self.install.shutil, "copytree") as copytree:
                    with self.assertRaises(ValueError):
                        self.install.copy_skill(src, dest)
            # The copy must not have run through the link: the staging tree
            # would land inside the link's target.
            copytree.assert_not_called()
            self.assertEqual(list(elsewhere.iterdir()), [])

    def test_removes_existing_skill_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            skill_dest = dest / "complete-codebase-review"
            skill_dest.mkdir(parents=True)
            (skill_dest / "old.txt").write_text("old")

            self.install.copy_skill(src, dest)

            self.assertTrue(skill_dest.exists())
            self.assertTrue((skill_dest / "SKILL.md").exists())
            self.assertFalse((skill_dest / "old.txt").exists())

    def test_removes_readonly_skill_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            skill_dest = dest / "complete-codebase-review"
            skill_dest.mkdir(parents=True)
            ro_file = skill_dest / "readonly.txt"
            ro_file.write_text("read-only")
            os.chmod(str(ro_file), stat.S_IRUSR | stat.S_IXUSR)
            try:
                result = self.install.copy_skill(src, dest)
            except NameError:
                self.fail("copy_skill raised NameError (missing 'import stat')")
            self.assertTrue(result.exists())
            self.assertTrue((result / "SKILL.md").exists())

    def test_removes_existing_skill_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            skill_dest = dest / "complete-codebase-review"
            skill_dest.parent.mkdir(parents=True)
            skill_dest.write_text("not-a-dir")

            self.install.copy_skill(src, dest)

            self.assertTrue(skill_dest.exists())
            self.assertTrue(skill_dest.is_dir())
            self.assertTrue((skill_dest / "SKILL.md").exists())

    def test_sweeps_stale_staging_and_backup_trees(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            stale_staging = dest / (self.install.STAGING_PREFIX + "999")
            stale_backup = dest / (self.install.PREVIOUS_PREFIX + "999")
            stale_staging.mkdir()
            stale_backup.mkdir()
            (stale_staging / "left.txt").write_text("left")
            # Age them past the liveness window: a young tree may belong to a
            # run that is still working, an old one is a crash.
            old = time.time() - self.install.LEFTOVER_MAX_AGE_SEC - 60
            os.utime(stale_staging, (old, old))
            os.utime(stale_backup, (old, old))

            self.install.copy_skill(src, dest)

            self.assertFalse(stale_staging.exists())
            self.assertFalse(stale_backup.exists())
            self.assertTrue((dest / "complete-codebase-review" / "SKILL.md").exists())

    def test_keeps_a_young_staging_tree(self):
        # A concurrent install owns its staging tree; age is the only liveness
        # signal available on Windows, so a fresh one must survive.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            live = dest / (self.install.STAGING_PREFIX + str(os.getpid() + 1))
            live.mkdir()
            (live / "SKILL.md").write_text("in flight")

            self.install.copy_skill(src, dest)

            self.assertTrue((live / "SKILL.md").exists())

    def test_keeps_a_young_leftover_named_for_our_own_pid(self):
        # Pids are reused: a crashed run's backup can carry the pid this run
        # would use. Deleting it before the copy can destroy the only copy of
        # the previous install, so the backup name must be this run's alone.
        # The install has to be there for this run to park it: without one
        # nothing writes the name the leftover carries, and the leftover
        # survives for a reason that has nothing to do with the collision.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            skill_dest = dest / "complete-codebase-review"
            skill_dest.mkdir()
            (skill_dest / "SKILL.md").write_text("installed")
            crashed = dest / (self.install.PREVIOUS_PREFIX + str(os.getpid()))
            crashed.mkdir()
            (crashed / "SKILL.md").write_text("survivor")

            self.install.copy_skill(src, dest)

            # The install went in, so this run did park the old tree under a
            # name of its own and never touched the crashed one.
            self.assertTrue((skill_dest / "SKILL.md").exists())
            self.assertEqual(
                (crashed / "SKILL.md").read_text(encoding="utf-8"),
                "survivor",
            )

    def test_keeps_a_link_like_leftover_the_age_rule_would_delete(self):
        # A parked link keeps the age of the link the user configured: a
        # link's own timestamp cannot be refreshed on every platform, so the
        # age rule would delete a rollback copy while the install that parked
        # it is still running.
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            outside = Path(tmpdir) / "outside"
            outside.mkdir()
            parked = dest / (self.install.PREVIOUS_PREFIX + "123-abc")
            try:
                create_directory_link(parked, outside)
            except OSError as exc:
                self.skipTest("cannot create a directory link: " + str(exc))
            real_time = self.install.time.time
            # Push the clock past the liveness window so the age rule would
            # select the parked link.
            with patch.object(
                    self.install.time, "time",
                    lambda: real_time() + self.install.LEFTOVER_MAX_AGE_SEC + 60):
                self.install._sweep_leftovers(dest)

            self.assertTrue(parked.exists())
            # An explicit uninstall still removes it.
            self.install._sweep_leftovers(dest, max_age=0)
            self.assertFalse(parked.exists())

    def test_update_leaves_no_previous_tree_behind(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            self.install.copy_skill(src, dest)
            (src / "SKILL.md").write_text("name: updated")
            self.install.copy_skill(src, dest)

            self.assertEqual(
                [p.name for p in dest.iterdir() if p.name.startswith(".")],
                [],
            )
            self.assertEqual(
                (dest / "complete-codebase-review" / "SKILL.md").read_text(
                    encoding="utf-8"),
                "name: updated",
            )

    def test_failed_swap_restores_previous_install(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            skill_dest = dest / "complete-codebase-review"
            skill_dest.mkdir(parents=True)
            (skill_dest / "SKILL.md").write_text("old install")

            real_replace = self.install.os.replace

            def swap_refused(source, target):
                if self.install.STAGING_PREFIX in str(source):
                    raise OSError("swap refused")
                return real_replace(source, target)

            with patch.object(self.install.os, "replace", swap_refused):
                with self.assertRaises(OSError):
                    self.install.copy_skill(src, dest)

            self.assertEqual(
                (skill_dest / "SKILL.md").read_text(encoding="utf-8"),
                "old install",
            )

    def test_failed_swap_restores_a_link_like_install(self):
        # A link is parked rather than deleted, so a failed swap leaves the
        # user's configured path in place and the link's target untouched.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            root = Path(tmpdir)
            dest = root / "dest"
            dest.mkdir()
            external = root / "external"
            external.mkdir()
            (external / "SKILL.md").write_text("external", encoding="utf-8")
            skill_dest = dest / "complete-codebase-review"
            try:
                create_directory_link(skill_dest, external)
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))

            real_replace = self.install.os.replace

            def swap_refused(source, target):
                if self.install.STAGING_PREFIX in str(source):
                    raise OSError("swap refused")
                return real_replace(source, target)

            with patch.object(self.install.os, "replace", swap_refused):
                with self.assertRaises(OSError):
                    self.install.copy_skill(src, dest)

            self.assertTrue(self.install._is_link_like(skill_dest))
            self.assertEqual(
                (external / "SKILL.md").read_text(encoding="utf-8"),
                "external",
            )

    def test_parked_previous_tree_is_stamped(self):
        # A rename keeps the tree's old mtime, which makes the live backup
        # look like a crashed run's leftover to a concurrent age-based sweep.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            self.install.copy_skill(src, dest)
            skill_dest = dest / "complete-codebase-review"
            old = time.time() - self.install.LEFTOVER_MAX_AGE_SEC - 60
            os.utime(str(skill_dest), (old, old))

            ages = []
            real_remove = self.install._remove_tree

            def spy(path):
                if Path(path).name.startswith(self.install.PREVIOUS_PREFIX):
                    ages.append(time.time() - Path(path).lstat().st_mtime)
                return real_remove(path)

            with patch.object(self.install, "_remove_tree", spy):
                self.install.copy_skill(src, dest)
            self.assertEqual(len(ages), 1)
            self.assertLess(ages[0], self.install.LEFTOVER_MAX_AGE_SEC)

    def test_previous_tree_is_stamped_before_the_rename(self):
        # A concurrent sweep judges age from the mtime the parked entry has
        # when it appears. Refreshing that mtime after the rename leaves a
        # window in which the backup still carries the old install's age and
        # can be swept away, so the stamp must happen while the tree is still
        # at its live name.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            self.install.copy_skill(src, dest)
            old = time.time() - self.install.LEFTOVER_MAX_AGE_SEC - 60
            os.utime(str(dest / "complete-codebase-review"), (old, old))

            ages = []
            real_replace = os.replace

            def spy(src_path, dst_path):
                if Path(dst_path).name.startswith(
                    self.install.PREVIOUS_PREFIX
                ):
                    ages.append(
                        time.time() - Path(src_path).lstat().st_mtime
                    )
                return real_replace(src_path, dst_path)

            with patch.object(self.install.os, "replace", spy):
                self.install.copy_skill(src, dest)
            self.assertEqual(len(ages), 1)
            self.assertLess(ages[0], self.install.LEFTOVER_MAX_AGE_SEC)

    def test_failed_stamp_leaves_the_live_install_in_place(self):
        # Parking a tree with its old mtime lets a concurrent sweep delete the
        # only rollback copy, so a failed stamp must abort before the move.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            self.install.copy_skill(src, dest)
            skill_dest = dest / "complete-codebase-review"
            real_utime = os.utime

            def refuse_park(path, *args, **kwargs):
                if Path(path) in (skill_dest, skill_dest.resolve()):
                    raise OSError("stamp denied")
                return real_utime(path, *args, **kwargs)

            with patch.object(self.install.os, "utime", refuse_park):
                with self.assertRaises(OSError) as caught:
                    self.install.copy_skill(src, dest)
            self.assertIn("mtime", str(caught.exception))
            self.assertTrue((skill_dest / "SKILL.md").exists())
            self.assertEqual(
                list(dest.glob(self.install.PREVIOUS_PREFIX + "*")), []
            )

    def test_a_concurrent_sweep_during_a_long_copy_keeps_the_staging_tree(self):
        # The sweep that clears a crashed run's leftovers judges a tree by
        # age: anything older than an hour is assumed to belong to a dead
        # run. A copy that takes over an hour leaves the staging tree
        # looking stale, so a concurrent install's sweep deletes it while
        # the copy is still writing, and the copy fails on a file that was
        # there a moment ago. The tree's mtime is refreshed as the file is
        # copied, so the sweep sees a live run and keeps the tree.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            install = self.install
            real_open = open
            state = {"reads": 0, "swept": False, "sweeping": False,
                     "tree": None}
            removals = []

            class Reader(object):
                """The source file, with the copy slowed down around it."""

                def __init__(self, handle):
                    self.handle = handle

                def read(self, size=-1):
                    state["reads"] += 1
                    data = self.handle.read(size)
                    if state["reads"] == 1:
                        # The copy has been running for over an hour, so
                        # the staging tree looks stale by now.
                        old = time.time() - install.LEFTOVER_MAX_AGE_SEC - 60
                        trees = list(dest.glob(install.STAGING_PREFIX + "*"))
                        if not trees:
                            raise AssertionError("no staging tree to age")
                        state["tree"] = trees[0]
                        os.utime(str(trees[0]), (old, old))
                    elif state["reads"] == 2:
                        # A concurrent install sweeps the leftovers while
                        # this copy is still running.
                        state["sweeping"] = True
                        install._sweep_leftovers(dest)
                        state["sweeping"] = False
                        state["swept"] = True
                    return data

                def close(self):
                    self.handle.close()

                def __enter__(self):
                    return self

                def __exit__(self, *exc_info):
                    self.close()
                    return False

            def patched_open(path, mode="r", *args, **kwargs):
                handle = real_open(path, mode, *args, **kwargs)
                if "b" in mode and str(path).startswith(str(src)):
                    return Reader(handle)
                return handle

            def spy(path):
                # The sweep's decision is what matters, so the removal is
                # recorded instead of carried out: the copy has to survive
                # it either way. The install's own cleanup of the staging
                # tree is not the sweep's decision and is left out.
                if state["sweeping"]:
                    removals.append(Path(path))

            with patch("builtins.open", patched_open), \
                 patch.object(install, "_remove_tree", spy):
                install.copy_skill(src, dest)

            # The sweep ran while the copy was in flight.
            self.assertTrue(
                state["swept"], "the sweep never ran during the copy"
            )
            self.assertIsNotNone(state["tree"])
            # The sweep did not take the staging tree for a leftover: the
            # tree was fresh, so the run that owns it is still alive.
            self.assertNotIn(state["tree"], removals)
            # The install went in.
            self.assertTrue(
                (dest / "complete-codebase-review" / "SKILL.md").exists()
            )

    def test_does_not_copy_a_credential_override_into_the_install(self):
        # The credential rule is about the words the file is named
        # after: .envrc.local is the local override of .envrc and holds
        # the same secrets, and a qualifier in front of the word does
        # not change what the file is (aws-credentials.json). None of
        # them may be copied into the skill tree.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir, {
                ".envrc.local": "export SECRET=1\n",
                "credentials.yaml": "password: hunter2\n",
                "secrets.json": '{"token": "abc"}\n',
                "aws-credentials.json": '{"secret": "abc"}\n',
                "db-secrets.yaml": "password: hunter2\n",
            })
            dest = Path(tmpdir) / "dest"
            self.install.copy_skill(src, dest)
            installed = dest / "complete-codebase-review"
            for name in (
                ".envrc.local", "credentials.yaml", "secrets.json",
                "aws-credentials.json", "db-secrets.yaml",
            ):
                self.assertFalse((installed / name).exists())
            # The skill itself is there.
            self.assertTrue((installed / "SKILL.md").exists())

    def test_does_not_copy_a_deployment_environment_file_into_the_install(self):
        # A deployment secrets file is named after the environment it
        # configures (prod.env, staging.env), not after the word "env"
        # alone, so the extension is what marks it. It must not be
        # copied into the skill tree.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir, {
                "prod.env": "DATABASE_URL=postgres://user:pass@host/db\n",
                "staging.env": "API_KEY=abc123\n",
            })
            dest = Path(tmpdir) / "dest"
            self.install.copy_skill(src, dest)
            installed = dest / "complete-codebase-review"
            for name in ("prod.env", "staging.env"):
                self.assertFalse((installed / name).exists())
            # The skill itself is there.
            self.assertTrue((installed / "SKILL.md").exists())

    def test_installs_into_a_directory_inside_the_source_tree(self):
        # The staging tree is created inside the destination, so a
        # destination inside the source tree is copied into itself: the
        # copy walks into the destination, finds the staging tree it is
        # building, and copies that too, until the copy fails. The
        # destination is left out of the copy instead, so the install
        # succeeds and carries the source tree without the directory it
        # installs into.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = src / "out"
            dest.mkdir()
            result = self.install.copy_skill(src, dest)
            self.assertTrue((result / "SKILL.md").exists())
            self.assertTrue((result / "README.md").exists())
            # The destination is not part of the copy.
            self.assertFalse((result / "out").exists())
            # The source tree keeps its own files, and the install lands
            # in the destination inside it.
            self.assertTrue((src / "SKILL.md").exists())
            self.assertTrue((src / "out" / "complete-codebase-review").exists())

    def test_refuses_to_install_into_its_own_source_directory(self):
        # The source directory is the thing being copied, so installing
        # into it would replace it with a copy of itself.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            with self.assertRaises(ValueError) as caught:
                self.install.copy_skill(src, src)
            self.assertIn("source directory", str(caught.exception))
            # Nothing was written.
            self.assertEqual(
                list(src.glob(self.install.STAGING_PREFIX + "*")), []
            )

    def test_a_concurrent_park_leaves_the_older_backup_alone(self):
        # Two installs overlap. The second one parks the tree the first
        # one just put in place, so the live install is briefly missing.
        # The first run must not put its own older backup back in that
        # gap: the backup predates the tree the second run parked, and
        # restoring it leaves the stale version installed. The backup
        # stays a leftover for the next run's sweep instead.
        #
        # The second run is simulated faithfully: after parking, it
        # cleans up the way the installer does, so its parked tree goes
        # back when the live install is missing and is removed when
        # another install put one in place. The user is left with a
        # usable install either way.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            skill_dest = dest / "complete-codebase-review"
            skill_dest.mkdir()
            (skill_dest / "SKILL.md").write_text(
                "old install", encoding="utf-8"
            )
            real_replace = os.replace
            state = {"parked": False}
            second_backup = dest / (
                self.install.PREVIOUS_PREFIX + "second-run"
            )

            def replacing(source, target):
                if (
                    Path(source).name.startswith(self.install.STAGING_PREFIX)
                    and Path(target) == skill_dest
                ):
                    # This run's swap lands, and a second install parks the
                    # live tree straight away: the live install is missing
                    # and the second run is about to put its own tree
                    # there.
                    real_replace(source, target)
                    real_replace(str(skill_dest), str(second_backup))
                    state["parked"] = True
                    return
                return real_replace(source, target)

            with patch.object(self.install.os, "replace", replacing):
                self.install.copy_skill(src, dest)

            self.assertTrue(state["parked"])
            # The second run cleans up the way the installer does: its
            # parked tree goes back when the live install is missing, and
            # is removed when another install put one in place.
            if os.path.lexists(skill_dest):
                self.install._remove_tree(second_backup)
            else:
                real_replace(str(second_backup), str(skill_dest))
            # The user is left with a usable install, and it is the newer
            # tree, not the stale backup the first run kept.
            self.assertTrue(os.path.lexists(skill_dest))
            self.assertEqual(
                (skill_dest / "SKILL.md").read_text(encoding="utf-8"),
                "name: test-skill",
            )
            # The older backup is still there, as a leftover.
            old_backups = [
                path for path in dest.glob(self.install.PREVIOUS_PREFIX + "*")
                if (path / "SKILL.md").read_text(encoding="utf-8")
                == "old install"
            ]
            self.assertEqual(len(old_backups), 1)

    def test_a_concurrent_sweep_during_a_directory_walk_keeps_the_staging_tree(self):
        # The sweep that clears a crashed run's leftovers judges a tree by
        # age, so a copy that is still working has to keep saying so. The
        # heartbeat used to run only when a file was copied: a tree of
        # directories copies no file at all, and a slow traversal can spend
        # a long time between two files, so the staging tree looked stale
        # and a concurrent install's sweep deleted it mid-copy.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir, {"a/b/c": None})
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            install = self.install
            real_filter = install._ignore_skill_files
            target = dest
            state = {"tree": None, "swept": False, "sweeping": False}
            removals = []

            def filtering(path, names, dest=None, collector=None):
                walked = str(path).replace("\\", "/")
                if walked.endswith("/a/b"):
                    # The walk has been going for a long time, so the
                    # staging tree looks stale by now.
                    trees = list(target.glob(install.STAGING_PREFIX + "*"))
                    if not trees:
                        raise AssertionError("no staging tree to age")
                    state["tree"] = trees[0]
                    old = time.time() - install.LEFTOVER_MAX_AGE_SEC - 60
                    os.utime(str(trees[0]), (old, old))
                elif walked.endswith("/a/b/c"):
                    # A concurrent install sweeps the leftovers while this
                    # copy is still walking the tree.
                    state["sweeping"] = True
                    install._sweep_leftovers(target)
                    state["sweeping"] = False
                    state["swept"] = True
                return real_filter(path, names, dest=dest, collector=collector)

            def spy(path):
                # Only the sweep's decision is recorded: the install's own
                # cleanup of the staging tree is not the sweep's decision.
                if state["sweeping"]:
                    removals.append(Path(path))

            with patch.object(install, "_ignore_skill_files", filtering), \
                 patch.object(install, "_remove_tree", spy):
                install.copy_skill(src, dest)

            # The sweep ran while the copy was walking the tree.
            self.assertTrue(state["swept"], "the sweep never ran")
            self.assertIsNotNone(state["tree"])
            # The sweep did not take the staging tree for a leftover: the
            # tree was fresh, so the run that owns it is still alive.
            self.assertNotIn(state["tree"], removals)
            # The install went in.
            self.assertTrue(
                (dest / "complete-codebase-review" / "SKILL.md").exists()
            )

    def test_uninstall_leaves_the_trees_of_an_install_that_is_working(self):
        # An install that is working owns a staging tree it is writing and,
        # between the park and the swap, the backup it would put back if the
        # swap failed. An uninstall that removes them breaks that install and
        # takes its rollback copy with it. The leftovers of runs that are not
        # working are still removed.
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            token = "1234-abcdef"
            staging = dest / (self.install.STAGING_PREFIX + token)
            staging.mkdir()
            (staging / "SKILL.md").write_text("in flight", encoding="utf-8")
            backup = dest / (self.install.PREVIOUS_PREFIX + token)
            backup.mkdir()
            (backup / "SKILL.md").write_text("rollback", encoding="utf-8")
            # A parked link keeps the age of the link the user configured,
            # and on Windows that timestamp cannot be refreshed, so the
            # backup's own age says nothing about who owns it. The staging
            # tree is aged as well: a tree's timestamp is not proof that
            # its run is alive, only the lock the run holds is.
            old = time.time() - self.install.LEFTOVER_MAX_AGE_SEC - 60
            os.utime(str(backup), (old, old))
            os.utime(str(staging), (old, old))
            crashed = dest / (self.install.PREVIOUS_PREFIX + "9999-deadbeef")
            crashed.mkdir()
            (crashed / "SKILL.md").write_text("crashed", encoding="utf-8")
            # The run that owns the trees holds an OS lock. That lock is
            # what says the run is still working: the kernel drops it when
            # the process dies, so a crashed run's lock is free.
            lock = self.install._RunLock(
                self.install._run_lock_path(dest, token)
            )
            lock.acquire()
            try:
                self.install.remove_skill(dest, dry_run=False)
            finally:
                lock.release()

            # The working install keeps its staging tree and its rollback.
            self.assertTrue(staging.exists())
            self.assertTrue(backup.exists())
            # The crashed run's tree is gone.
            self.assertFalse(crashed.exists())

    def test_a_fresh_tree_of_an_install_that_is_working_is_left_alone(self):
        # A run refreshes its tree's mtime while it copies, so a working
        # run's tree is the freshest one in the destination. The lock, not
        # the age, says the run is alive: an uninstall that went by age
        # would take the staging tree out from under a copy in progress.
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            token = "2468-cafed00d"
            staging = dest / (self.install.STAGING_PREFIX + token)
            staging.mkdir()
            (staging / "SKILL.md").write_text("in flight", encoding="utf-8")
            lock = self.install._RunLock(
                self.install._run_lock_path(dest, token)
            )
            lock.acquire()
            try:
                removed = self.install.remove_skill(dest, dry_run=False)
            finally:
                lock.release()

            self.assertTrue(staging.exists())
            # Nothing was removed, and the install can still put the skill
            # back, so the caller must not be told the uninstall succeeded.
            self.assertFalse(removed)

    def test_the_sweep_checks_the_lock_of_every_tree_it_would_remove(self):
        # The liveness answer is taken per tree, at the moment the tree is
        # about to go, not from a set gathered before the trees are listed.
        # A run that starts inside that window still holds its lock, and its
        # staging tree has to survive the sweep.
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            token = "1357-beefcafe"
            staging = dest / (self.install.STAGING_PREFIX + token)
            staging.mkdir()
            (staging / "SKILL.md").write_text("in flight", encoding="utf-8")
            old = time.time() - self.install.LEFTOVER_MAX_AGE_SEC - 60
            os.utime(str(staging), (old, old))
            lock = self.install._RunLock(
                self.install._run_lock_path(dest, token)
            )
            lock.acquire()
            try:
                # Force a stale snapshot: the sweep must not trust one.
                with patch.object(
                        self.install, "_live_runs", lambda path: set()):
                    swept = self.install._sweep_leftovers(dest)
            finally:
                lock.release()

            self.assertTrue(staging.exists())
            self.assertTrue(swept)

    def test_a_free_lock_file_does_not_protect_a_crashed_run(self):
        # The kernel drops a run's lock when the process dies, so a lock
        # file that nobody holds belongs to a run that is gone. Its trees
        # are still removed, or a crash would leave the skill behind for
        # ever. The file is aged past the create-then-lock grace: a lock
        # file this old cannot belong to a run that is starting up.
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            token = "4321-deadbeef"
            staging = dest / (self.install.STAGING_PREFIX + token)
            staging.mkdir()
            (staging / "SKILL.md").write_text("crashed", encoding="utf-8")
            lock_path = self.install._run_lock_path(dest, token)
            lock_path.write_bytes(b"\0")
            old = time.time() - self.install.LOCK_FILE_GRACE_SEC - 60
            os.utime(str(lock_path), (old, old))

            self.install.remove_skill(dest, dry_run=False)

            self.assertFalse(staging.exists())
            # The lock file of a run that is gone is litter.
            self.assertFalse(lock_path.exists())

    def test_a_fresh_lock_file_is_left_for_the_run_that_is_creating_it(self):
        # A run creates its lock file and locks it a moment later. A sweep
        # that ran in that gap would remove the file, and the run would then
        # hold a lock with no name: the next sweep would take its trees for a
        # crashed run's. A fresh file is left alone, and a later sweep still
        # removes it once no run can be starting up behind it.
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            token = "5678-cafebabe"
            lock_path = self.install._run_lock_path(dest, token)
            lock_path.write_bytes(b"\0")

            self.install._sweep_run_locks(dest)

            self.assertTrue(lock_path.exists())

            old = time.time() - self.install.LOCK_FILE_GRACE_SEC - 60
            os.utime(str(lock_path), (old, old))
            self.install._sweep_run_locks(dest)

            self.assertFalse(lock_path.exists())

    def test_a_platform_without_a_locking_module_still_installs(self):
        # A platform that has neither msvcrt nor fcntl cannot hold a lock, so
        # the liveness signal is simply absent. The install has to keep
        # working there instead of failing on a primitive the platform does
        # not provide.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            with patch.object(self.install, "_msvcrt", None), \
                 patch.object(self.install, "_fcntl", None):
                self.install.copy_skill(src, dest)
                self.assertTrue(
                    (dest / "complete-codebase-review" / "SKILL.md").exists()
                )
                lock = self.install._RunLock(
                    self.install._run_lock_path(dest, "1234-cafe")
                )
                self.assertIs(lock.acquire(), lock)
                self.assertIsNone(lock._handle)
                lock.release()
                # An aged free lock file is still swept: with no lock to hold,
                # nothing says a run owns it.
                token = "9999-feedface"
                staging = dest / (self.install.STAGING_PREFIX + token)
                staging.mkdir()
                (staging / "SKILL.md").write_text("crashed", encoding="utf-8")
                lock_path = self.install._run_lock_path(dest, token)
                lock_path.write_bytes(b"\0")
                old = time.time() - self.install.LOCK_FILE_GRACE_SEC - 60
                os.utime(str(staging), (old, old))
                os.utime(str(lock_path), (old, old))
                self.install.remove_skill(dest, dry_run=False)
            self.assertFalse(staging.exists())
            self.assertFalse(lock_path.exists())

    def test_the_install_leaves_no_lock_file_behind(self):
        # The lock file is removed when the run is done: the skill tree
        # would collect one lock per install otherwise.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            dest.mkdir()
            self.install.copy_skill(src, dest)
            self.assertEqual(
                list(dest.glob(self.install.RUN_LOCK_PREFIX + "*")), []
            )

    def test_calls_copytree_with_ignore_patterns(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            dest = Path(tmpdir) / "dest"
            self.install.copy_skill(src, dest)
            skill_dest = dest / "complete-codebase-review"
            self.assertTrue(skill_dest.exists())
            self.assertTrue((skill_dest / "SKILL.md").exists())

    def test_copy_skill_includes_karpathy_guidelines(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir, {
                "karpathy-guidelines.md": "# Guidelines",
            })
            dest = Path(tmpdir) / "dest"
            result = self.install.copy_skill(src, dest)

            self.assertTrue((result / "karpathy-guidelines.md").exists())

    def test_copy_skill_to_file_path_raises_oserror(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            file_target = Path(tmpdir) / "file.txt"
            file_target.write_text("not a directory")
            with self.assertRaises(OSError):
                self.install.copy_skill(src, file_target)

    def test_ignore_patterns_excludes_expected_items(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir, {
                ".git": None,
                "__pycache__": None,
                "install.py": "",
                "install.sh": "",
                "install.ps1": "",
                ".skills": None,
                ".env": "",
                ".secret": "",
                ".credentials": "",
                ".code-review-cache": None,
                "foo.pyc": "",
                "orchestrator-rules.md": "",
                "keep.py": "",
            })
            dest = Path(tmpdir) / "dest"
            result = self.install.copy_skill(src, dest)

            self.assertTrue((result / "keep.py").exists())
            self.assertTrue((result / "SKILL.md").exists())
            self.assertFalse((result / ".git").exists())
            self.assertFalse((result / "__pycache__").exists())
            self.assertFalse((result / "install.py").exists())
            self.assertFalse((result / "foo.pyc").exists())
            self.assertFalse((result / "orchestrator-rules.md").exists())

    def test_copy_skill_skips_foreign_skills_index(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir, {
                ".skills-index.json": '{"skills": []}',
                "skills/review/SKILL.md": "name: review",
            })
            dest = Path(tmpdir) / "dest"
            result = self.install.copy_skill(src, dest)

            self.assertFalse((result / ".skills-index.json").exists())
            self.assertTrue((result / "SKILL.md").exists())
            self.assertTrue((result / "skills" / "review" / "SKILL.md").exists())

    def test_copy_skill_normal_tree_copies_nested_content(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir, {
                "ccr/pipeline.json": "{}",
                "skills/review/SKILL.md": "name: review",
                "helpers/note.md": "# Note",
            })
            dest = Path(tmpdir) / "dest"
            result = self.install.copy_skill(src, dest)

            self.assertTrue((result / "SKILL.md").exists())
            self.assertTrue((result / "README.md").exists())
            self.assertTrue((result / "ccr" / "pipeline.json").exists())
            self.assertTrue((result / "skills" / "review" / "SKILL.md").exists())
            self.assertTrue((result / "helpers" / "note.md").exists())

    def test_sweep_refuses_a_link_like_target(self):
        # A directory swapped for a link must not send the sweep through it
        # and delete same-named trees inside the link's target.
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            real = root / "external"
            (real / (self.install.STAGING_PREFIX + "1")).mkdir(parents=True)
            link = root / "dest"
            try:
                create_directory_link(link, real)
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))
            with patch.object(self.install.sys, "stdout",
                              new_callable=io.StringIO):
                self.assertFalse(
                    self.install._sweep_leftovers(link, max_age=0)
                )
            self.assertTrue(
                (real / (self.install.STAGING_PREFIX + "1")).exists()
            )

    def test_link_like_dest_dir_is_refused(self):
        # A link at the destination would move the containment root onto its
        # target, so the old install would be deleted from there.
        with tempfile.TemporaryDirectory() as tmpdir:
            src = self._make_src(tmpdir)
            root = Path(tmpdir)
            external = root / "external"
            (external / "complete-codebase-review").mkdir(parents=True)
            sentinel = external / "complete-codebase-review" / "SKILL.md"
            sentinel.write_text("external sentinel", encoding="utf-8")
            try:
                create_directory_link(root / "dest", external)
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))
            with patch.object(self.install.sys, "stdout", new_callable=io.StringIO):
                with self.assertRaises(ValueError) as ctx:
                    self.install.copy_skill(src, root / "dest")
            self.assertIn("link-like target", str(ctx.exception))
            self.assertEqual(
                sentinel.read_text(encoding="utf-8"), "external sentinel")

    def test_permission_error_is_raised(self):
        with patch.object(self.install.shutil, "copytree",
                          side_effect=PermissionError("denied")), \
             patch.object(self.install, "print_error") as mock_print_error:
            with tempfile.TemporaryDirectory() as tmpdir:
                src = self._make_src(tmpdir)
                dest = Path(tmpdir) / "dest"
                with self.assertRaises(PermissionError):
                    self.install.copy_skill(src, dest)
            mock_print_error.assert_called_once()

    def test_os_error_is_raised(self):
        with patch.object(self.install.shutil, "copytree",
                          side_effect=OSError("disk full")), \
             patch.object(self.install, "print_error") as mock_print_error:
            with tempfile.TemporaryDirectory() as tmpdir:
                src = self._make_src(tmpdir)
                dest = Path(tmpdir) / "dest"
                with self.assertRaises(OSError):
                    self.install.copy_skill(src, dest)
            mock_print_error.assert_called_once()

class TestPrintFunctions(_BaseInstallTest):
    """Tests for print_* helper functions."""

    def setUp(self):
        super().setUp()
        self.patcher = patch("sys.stdout", new_callable=io.StringIO)
        self.mock_stdout = self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        super().tearDown()

    def test_print_success_contains_green_code(self):
        with patch.object(sys.stdout, "isatty",
                          return_value=True), \
             patch.dict(os.environ, {}, clear=True):
            self.install.print_success("done")
        output = self.mock_stdout.getvalue()
        self.assertIn("SUCCESS", output)
        self.assertIn("\x1b[92m", output)
        self.assertIn("\x1b[0m", output)
        self.assertIn("done", output)

    def test_print_info_contains_blue_code(self):
        with patch.object(sys.stdout, "isatty",
                          return_value=True), \
             patch.dict(os.environ, {}, clear=True):
            self.install.print_info("hello")
        output = self.mock_stdout.getvalue()
        self.assertIn("INFO", output)
        self.assertIn("\x1b[94m", output)
        self.assertIn("\x1b[0m", output)
        self.assertIn("hello", output)

    def test_print_error_contains_red_code(self):
        with patch.object(sys.stdout, "isatty",
                          return_value=True), \
             patch.dict(os.environ, {}, clear=True):
            self.install.print_error("fail")
        output = self.mock_stdout.getvalue()
        self.assertIn("ERROR", output)
        self.assertIn("\x1b[91m", output)
        self.assertIn("\x1b[0m", output)
        self.assertIn("fail", output)

    def test_multiple_calls_accumulate(self):
        with patch.object(sys.stdout, "isatty",
                          return_value=True), \
             patch.dict(os.environ, {}, clear=True):
            self.install.print_info("first")
            self.install.print_success("second")
            self.install.print_error("third")
        output = self.mock_stdout.getvalue()
        self.assertIn("first", output)
        self.assertIn("second", output)
        self.assertIn("third", output)

    def test_output_ends_with_newline(self):
        self.install.print_info("line")
        output = self.mock_stdout.getvalue()
        self.assertTrue(output.endswith("\n"))


class TestMainArgparse(_BaseInstallTest):

    def test_dry_run_does_not_call_copy_skill(self):
        with patch("sys.argv", ["install.py", "--dry-run"]), \
             patch.object(self.install, "get_target_dirs",
                          return_value={"Claude Code":
                                        Path("/home/user/.claude/skills")}), \
             patch.object(self.install, "copy_skill") as mock_copy, \
             patch.object(Path, "exists", return_value=True), \
             patch("sys.stdout", new_callable=io.StringIO):
            self.install.main()
        mock_copy.assert_not_called()

    def test_target_flag_installs_to_specified_dir(self):
        with patch("sys.argv",
                   ["install.py", "--target", "/custom/dir"]), \
             patch.object(self.install, "copy_skill") as mock_copy, \
             patch("sys.stdout", new_callable=io.StringIO):
            mock_copy.return_value = Path(
                "/custom/dir/complete-codebase-review").resolve()
            self.install.main()
        mock_copy.assert_called_once()
        self.assertEqual(mock_copy.call_args[0][1], Path("/custom/dir").resolve())

    def test_dry_run_auto_detect_prints_dry_run_complete_not_installed(self):
        with patch("sys.argv", ["install.py", "--dry-run"]), \
             patch.object(self.install, "get_target_dirs",
                          return_value={"Claude Code":
                                        Path("/home/user/.claude/skills")}), \
             patch.object(self.install, "copy_skill") as mock_copy, \
             patch.object(Path, "exists", return_value=True), \
             patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.install.main()
        mock_copy.assert_not_called()
        output = mock_stdout.getvalue()
        self.assertIn("Dry run complete", output)
        self.assertNotIn("Installation complete", output)

    def test_target_flag_dry_run(self):
        with patch("sys.argv", ["install.py", "--target", "/custom/dir", "--dry-run"]), \
             patch.object(self.install, "_validate_target_path",
                          return_value=Path("/custom/dir")), \
             patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.install.main()
        output = mock_stdout.getvalue()
        self.assertIn("[DRY-RUN] Would install to", output)
        self.assertIn("Dry run complete", output)


class TestMainFunction(_BaseInstallTestWithArgv):
    """Tests for main()."""

    def test_install_to_detected_agents(self):
        fake_dirs = {
            "Claude Code": Path("/home/user/.claude/skills"),
            "OpenCode": Path("/home/user/.opencode/skills"),
        }
        existing = {p.parent for p in fake_dirs.values()}
        fake_home = Path("/home/user").resolve()

        with patch.object(self.install, "get_target_dirs",
                          return_value=fake_dirs), \
             patch.object(self.install, "copy_skill",
                          return_value=Path(
                              "/installed/complete-codebase-review")) \
             as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout, \
             patch.object(Path, "home",
                          return_value=fake_home):
            with patch.object(Path, "exists", lambda p: p in existing):
                self.install.main()

        self.assertEqual(mock_copy.call_count, 2)
        output = mock_stdout.getvalue()
        self.assertIn("SUCCESS", output)
        self.assertIn("Installation complete!", output)

    def test_detected_but_failed_reports_failure_message(self):
        fake_dirs = {"Claude Code": Path("/home/user/.claude/skills")}
        existing = {p.parent for p in fake_dirs.values()}

        with patch.object(self.install, "get_target_dirs",
                          return_value=fake_dirs), \
             patch.object(self.install, "copy_skill",
                          side_effect=OSError("boom")), \
             patch.object(self.install, "_run_local_fallback"), \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", lambda p: p in existing):
                self.install.main()

        self.assertIn("No detected installations succeeded", mock_stdout.getvalue())

    def test_no_agent_configs_falls_back_to_local(self):
        fake_dirs = {
            "Claude Code": Path("/home/user/.claude/skills"),
            "OpenCode": Path("/home/user/.opencode/skills"),
        }

        with patch.object(self.install, "get_target_dirs",
                          return_value=fake_dirs), \
             patch.object(self.install, "copy_skill",
                          return_value=Path.cwd() / ".skills" /
                          "complete-codebase-review") as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=False):
                self.install.main()

        output = mock_stdout.getvalue()
        self.assertIn("No existing global tool configurations", output)
        self.assertIn("Installed to local directory", output)

    def test_local_fallback_when_parent_exists_but_target_missing(self):
        fake_dirs = {
            "Claude Code": Path("/home/user/.claude/skills"),
        }

        with patch.object(self.install, "get_target_dirs",
                          return_value=fake_dirs), \
             patch.object(self.install, "copy_skill",
                          return_value=Path.cwd() / ".skills" /
                          "complete-codebase-review") as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=False):
                self.install.main()

        output = mock_stdout.getvalue()
        self.assertIn("No existing global tool configurations", output)

    def test_copy_skill_failure_continues_to_next_agent(self):
        fake_dirs = {
            "Claude Code": Path("/home/user/.claude/skills"),
            "OpenCode": Path("/home/user/.opencode/skills"),
        }
        existing = {p.parent for p in fake_dirs.values()}

        with patch.object(self.install, "get_target_dirs",
                          return_value=fake_dirs), \
             patch.object(self.install, "copy_skill",
                          side_effect=[PermissionError("denied"),
                                       Path("/ok")]) as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout, \
             patch.object(Path, "home",
                          return_value=Path("/home/user").resolve()):
            with patch.object(Path, "exists", lambda p: p in existing):
                self.install.main()

        self.assertEqual(mock_copy.call_count, 2)
        output = mock_stdout.getvalue()
        self.assertIn("Failed to install to Claude Code", output)
        self.assertIn("Installed to OpenCode", output)
        self.assertIn("Installation complete!", output)

    def test_local_install_permission_error_exits(self):
        fake_dirs = {
            "Claude Code": Path("/home/user/.claude/skills"),
        }

        with patch.object(self.install, "get_target_dirs",
                          return_value=fake_dirs), \
             patch.object(self.install, "copy_skill",
                          side_effect=PermissionError("denied")) \
             as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=False):
                with self.assertRaises(SystemExit) as ctx:
                    self.install.main()

        self.assertEqual(ctx.exception.code, 1)

    def test_local_install_oserror_exits(self):
        fake_dirs = {
            "Claude Code": Path("/home/user/.claude/skills"),
        }

        with patch.object(self.install, "get_target_dirs",
                          return_value=fake_dirs), \
             patch.object(self.install, "copy_skill",
                          side_effect=OSError("disk full")) as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=False):
                with self.assertRaises(SystemExit) as ctx:
                    self.install.main()

        self.assertEqual(ctx.exception.code, 1)


class TestGitignoreWarning(_BaseInstallTestWithArgv):
    """Tests for gitignore warning in main() local fallback."""

    def test_gitignore_warning_shown_when_skills_present(self):
        gitignore_content = ".skills\n__pycache__\n"
        with patch.object(self.install, "get_target_dirs",
                          return_value={}), \
             patch.object(self.install, "copy_skill",
                          return_value=Path("/x")) as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=True), \
                 patch.object(Path, "read_text",
                              return_value=gitignore_content):
                self.install.main()
        output = mock_stdout.getvalue()
        self.assertIn("gitignore", output.lower())
        self.assertIn(".skills", output)

    def test_no_gitignore_warning_when_skills_absent(self):
        gitignore_content = "__pycache__\n*.pyc\n"
        with patch.object(self.install, "get_target_dirs",
                          return_value={}), \
             patch.object(self.install, "copy_skill",
                          return_value=Path("/x")) as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=True), \
                 patch.object(Path, "read_text",
                              return_value=gitignore_content):
                self.install.main()
        output = mock_stdout.getvalue()
        self.assertNotIn("gitignore", output.lower())

    def test_no_gitignore_warning_when_file_absent(self):
        with patch.object(self.install, "get_target_dirs",
                          return_value={}), \
             patch.object(self.install, "copy_skill",
                          return_value=Path("/x")) as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=False):
                self.install.main()
        output = mock_stdout.getvalue()
        self.assertNotIn("gitignore", output.lower())


class TestIsLinkLikePredicate(_BaseInstallTest):
    """_is_link_like applies the same rule as ccr.cli._is_link_like.

    The predicate is duplicated because install.py ships standalone. Its
    contract: a junction answers True, and a directory reparse point that is
    not a junction (volume mount point, cloud-placeholder directory) still
    answers True through the stat attribute fallback. A file reparse point
    that is not a symlink (an online-only placeholder) answers False, since
    reading it hydrates the file rather than following a link.
    """

    _ATTRS = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    _DIR = getattr(stat, "FILE_ATTRIBUTE_DIRECTORY", 0x10)
    _REPARSE_DIR = _ATTRS | _DIR

    def _fake_stat(self, attrs):
        fake = MagicMock()
        fake.st_file_attributes = attrs
        return fake

    def test_non_junction_reparse_point_is_link_like(self):
        with patch.object(self.install.os.path, "islink",
                          return_value=False), \
                patch.object(self.install.os.path, "isjunction",
                             return_value=False, create=True), \
                patch.object(self.install.os, "lstat",
                             return_value=self._fake_stat(self._REPARSE_DIR)):
            self.assertTrue(
                self.install._is_link_like("/some/cloud-placeholder")
            )

    def test_file_reparse_point_is_not_link_like(self):
        # An online-only file placeholder carries the reparse attribute but
        # is not a link; skipping it would silently omit it from a copy.
        with patch.object(self.install.os.path, "islink",
                          return_value=False), \
                patch.object(self.install.os.path, "isjunction",
                             return_value=False, create=True), \
                patch.object(self.install.os, "lstat",
                             return_value=self._fake_stat(self._ATTRS)):
            self.assertFalse(
                self.install._is_link_like("/some/online-only-file")
            )

    def test_junction_is_link_like(self):
        with patch.object(self.install.os.path, "islink",
                          return_value=False), \
                patch.object(self.install.os.path, "isjunction",
                             return_value=True, create=True):
            self.assertTrue(self.install._is_link_like("/some/junction"))

    def test_unanswerable_junction_falls_through_to_attribute(self):
        # ccr falls through when isjunction raises; returning False here
        # would let the installer follow a reparse point that ccr refuses.
        with patch.object(self.install.os.path, "islink",
                          return_value=False), \
                patch.object(self.install.os.path, "isjunction",
                             side_effect=OSError("unavailable"),
                             create=True), \
                patch.object(self.install.os, "lstat",
                             return_value=self._fake_stat(self._REPARSE_DIR)):
            self.assertTrue(self.install._is_link_like("/some/reparse"))

    def test_plain_directory_is_not_link_like(self):
        with patch.object(self.install.os.path, "islink",
                          return_value=False), \
                patch.object(self.install.os.path, "isjunction",
                             return_value=False, create=True), \
                patch.object(self.install.os, "lstat",
                             return_value=self._fake_stat(0x10)):
            self.assertFalse(self.install._is_link_like("/some/plain"))


class TestLinkLikeParity(_BaseInstallTest):
    """The standalone copy answers exactly like ccr.fileio.is_link_like.

    install.py cannot import ccr, so the predicate is written twice. These
    tests run one table of filesystem answers, and one set of real paths,
    through both copies: whichever drifts fails here instead of at an install
    that follows a junction the package would have refused.
    """

    _ATTRS = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    _DIR = getattr(stat, "FILE_ATTRIBUTE_DIRECTORY", 0x10)

    def _fake_stat(self, attrs):
        fake = MagicMock()
        fake.st_file_attributes = attrs
        return fake

    def _patch_answers(self, islink=False, junction=False, attrs=0,
                       islink_error=False, junction_error=False,
                       lstat_error=False):
        """Patch os.path/os so both copies read the same answers."""
        stack = contextlib.ExitStack()
        stack.enter_context(patch.object(
            self.install.os.path, "islink", create=True,
            side_effect=OSError("gone") if islink_error else None,
            return_value=False if islink_error else islink,
        ))
        stack.enter_context(patch.object(
            self.install.os.path, "isjunction", create=True,
            side_effect=OSError("gone") if junction_error else None,
            return_value=False if junction_error else junction,
        ))
        stack.enter_context(patch.object(
            self.install.os, "lstat",
            side_effect=OSError("gone") if lstat_error
            else None,
            return_value=None if lstat_error else self._fake_stat(attrs),
        ))
        return stack

    def test_both_copies_agree_on_every_answer(self):
        from ccr.fileio import is_link_like

        reparse_dir = self._ATTRS | self._DIR
        cases = [
            ("symlink", dict(islink=True), True),
            ("junction", dict(junction=True), True),
            ("directory reparse point", dict(attrs=reparse_dir), True),
            ("file reparse point", dict(attrs=self._ATTRS), False),
            ("plain directory", dict(attrs=self._DIR), False),
            ("unanswerable islink", dict(islink_error=True,
                                         attrs=reparse_dir), True),
            ("unanswerable junction", dict(junction_error=True,
                                           attrs=reparse_dir), True),
            ("unanswerable lstat", dict(lstat_error=True), False),
        ]
        for label, answers, expected in cases:
            with self.subTest(case=label):
                with self._patch_answers(**answers):
                    self.assertEqual(
                        self.install._is_link_like("/some/target"), expected
                    )
                    self.assertEqual(is_link_like("/some/target"), expected)

    def test_both_copies_agree_on_real_paths(self):
        from ccr.fileio import is_link_like

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain = root / "plain"
            plain.mkdir()
            afile = root / "file.txt"
            afile.write_text("x", encoding="utf-8")
            missing = root / "missing"
            paths = [plain, afile, missing]
            link = root / "link"
            try:
                create_directory_link(str(link), str(plain))
            except OSError:
                link = None
            else:
                paths.append(link)
            for path in paths:
                with self.subTest(path=path.name):
                    self.assertEqual(
                        self.install._is_link_like(path), is_link_like(path)
                    )
            if link is not None:
                self.assertTrue(self.install._is_link_like(link))


class TestValidateTargetPath(_BaseInstallTest):
    """Tests for _validate_target_path()."""

    def test_valid_absolute_path(self):
        result = self.install._validate_target_path(Path("/home/user/skills"))
        self.assertEqual(result, Path("/home/user/skills").resolve())

    def test_valid_relative_path(self):
        result = self.install._validate_target_path(Path("skills"))
        self.assertEqual(result, Path("skills").resolve())

    def test_path_traversal_detected(self):
        with self.assertRaises(ValueError) as ctx:
            self.install._validate_target_path(Path("/home/user/../../etc"))
        self.assertIn("Path traversal", str(ctx.exception))

    def test_path_traversal_simple(self):
        with self.assertRaises(ValueError):
            self.install._validate_target_path(Path("../evil"))

    def test_path_traversal_encoded(self):
        with self.assertRaises(ValueError):
            self.install._validate_target_path(Path("safe/../../etc"))

    def test_path_traversal_in_middle(self):
        with self.assertRaises(ValueError):
            self.install._validate_target_path(Path("/home/user/../other/skills"))

    def test_dot_without_dotdot_is_valid(self):
        result = self.install._validate_target_path(Path("./skills"))
        self.assertIsNotNone(result)

    def test_dotdot_substring_in_path_component_is_valid(self):
        result = self.install._validate_target_path(Path("/home/user/..safe"))
        self.assertEqual(result, Path("/home/user/..safe").resolve())

    def test_normal_path_with_symlinks_resolves(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            real = Path(tmpdir) / "real"
            real.mkdir()
            link = Path(tmpdir) / "link"
            try:
                link.symlink_to(real, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("Symlinks not supported on this platform")
            result = self.install._validate_target_path(link)
            self.assertEqual(result, real.resolve())

    def test_target_path_traversal_exits_with_error(self):
        with patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout, \
             patch("sys.argv", ["install.py", "--target", "/safe/../../etc"]):
            with self.assertRaises(SystemExit) as ctx:
                self.install.main()
        self.assertEqual(ctx.exception.code, 1)
        output = mock_stdout.getvalue()
        self.assertIn("Path traversal", output)

class TestInstallEscapedSymlinkValidation(unittest.TestCase):
    """A link resolving outside the skill dir aborts the install and cleanup.

    ``_ignore_skill_files`` keeps links out of the copy, but the validator is
    the last line of defence: a tree that already holds an escaping link must
    be refused, and the partial install must not survive the refusal.
    """

    def setUp(self):
        self.install = _import_install()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.outside = self.root / "outside"
        self.outside.mkdir()
        (self.outside / "secret.txt").write_text(
            "must not ship", encoding="utf-8"
        )

    def _tree_with_escaping_link(self):
        skill_dest = self.root / "complete-codebase-review"
        (skill_dest / "skills").mkdir(parents=True)
        (skill_dest / "SKILL.md").write_text("name: test", encoding="utf-8")
        try:
            create_directory_link(skill_dest / "skills" / "escape", self.outside)
        except OSError as exc:
            self.skipTest("directory links unavailable: " + str(exc))
        return skill_dest

    def test_link_pointing_outside_is_refused(self):
        skill_dest = self._tree_with_escaping_link()
        with self.assertRaises(ValueError) as ctx:
            self.install._validate_no_escaped_symlinks(skill_dest)
        message = str(ctx.exception)
        self.assertIn("points outside skill dir", message)
        self.assertIn("escape", message)

    def test_refused_tree_is_removed_but_link_target_survives(self):
        skill_dest = self._tree_with_escaping_link()
        with self.assertRaises(ValueError):
            self.install._validate_no_escaped_symlinks(skill_dest)
        self.assertFalse(skill_dest.exists())
        self.assertTrue((self.outside / "secret.txt").exists())

    def test_cleanup_does_not_follow_a_linked_skill_root(self):
        # The skill tree itself is a link. rmtree follows a junction on
        # Windows, so refusing the install must remove the link and leave
        # the tree it names, not delete the tree the link points at.
        target = self.root / "target"
        (target / "skills").mkdir(parents=True)
        (target / "SKILL.md").write_text("name: test", encoding="utf-8")
        try:
            create_directory_link(target / "skills" / "escape", self.outside)
        except OSError as exc:
            self.skipTest("directory links unavailable: " + str(exc))
        skill_dest = self.root / "complete-codebase-review"
        try:
            create_directory_link(skill_dest, target)
        except OSError as exc:
            self.skipTest("directory links unavailable: " + str(exc))
        with self.assertRaises(ValueError):
            self.install._validate_no_escaped_symlinks(skill_dest)
        self.assertFalse(skill_dest.exists())
        self.assertTrue((target / "SKILL.md").exists())


class TestUninstallLinkLikeSkills(_BaseInstallTest):
    """--uninstall must not follow a junctioned or symlinked .skills."""

    def test_link_like_skills_is_refused_and_target_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside"
            installed = outside / "complete-codebase-review"
            installed.mkdir(parents=True)
            (installed / "SKILL.md").write_text("keep me", encoding="utf-8")
            cwd = root / "work"
            cwd.mkdir()
            try:
                create_directory_link(cwd / ".skills", outside)
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))
            old = os.getcwd()
            try:
                os.chdir(str(cwd))
                with patch.object(self.install, "get_target_dirs",
                                  return_value={}), \
                     patch("sys.argv", ["install.py", "--uninstall"]), \
                     patch.object(self.install.sys, "stdout",
                                  new_callable=io.StringIO) as out:
                    code = self.install.main()
            finally:
                os.chdir(old)
            self.assertEqual(code, 1)
            self.assertIn("Uninstall incomplete", out.getvalue())
            self.assertTrue((installed / "SKILL.md").exists())


class TestUninstallLegacyOpenCode(_BaseInstallTest):
    """Auto-uninstall clears the pre-#86 OpenCode skill copy too."""

    def test_auto_uninstall_removes_the_legacy_opencode_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            legacy = home / ".opencode" / "skills" / (
                "complete-codebase-review"
            )
            legacy.mkdir(parents=True)
            (legacy / "SKILL.md").write_text("old install", encoding="utf-8")
            work = root / "work"
            work.mkdir()
            current = {
                "OpenCode": home / ".config" / "opencode" / "skills",
            }
            old = os.getcwd()
            try:
                os.chdir(str(work))
                with patch.object(self.install, "get_target_dirs",
                                  return_value=current), \
                     patch.object(Path, "home", return_value=home), \
                     patch.object(self.install.sys, "stdout",
                                  new_callable=io.StringIO) as out:
                    code = self.install._run_uninstall(None, False)
            finally:
                os.chdir(old)
            self.assertEqual(code, 0)
            self.assertFalse(legacy.exists())
            self.assertIn("legacy", out.getvalue())


class TestUninstallSwappedTargetDirectory(_BaseInstallTest):
    """A target swapped for a link after validation must not be followed.

    ``_run_uninstall`` validates ``.skills`` and then ``remove_skill`` looks
    at it again; between the two the directory can be replaced by a link to
    an external tree. The containment root must not follow that link, and the
    recursive delete must be refused.
    """

    def test_swapped_skills_is_refused_and_external_tree_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "work"
            skills = work / ".skills"
            local = skills / "complete-codebase-review"
            local.mkdir(parents=True)
            (local / "SKILL.md").write_text("local", encoding="utf-8")
            external = root / "external"
            (external / "complete-codebase-review").mkdir(parents=True)
            sentinel = external / "complete-codebase-review" / "SKILL.md"
            sentinel.write_text("external sentinel", encoding="utf-8")
            install = self.install
            resolve = install._resolve_local_skills

            def resolve_then_swap():
                resolved = resolve()
                skills.rename(work / ".skills-moved")
                try:
                    create_directory_link(skills, external)
                except OSError as exc:
                    self.skipTest("directory links unavailable: " + str(exc))
                return resolved

            old = os.getcwd()
            try:
                os.chdir(str(work))
                with patch.object(install, "_resolve_local_skills",
                                  resolve_then_swap), \
                     patch.object(install, "get_target_dirs",
                                  return_value={}), \
                     patch.object(install.sys, "stdout",
                                  new_callable=io.StringIO) as out:
                    code = install._run_uninstall(None, False)
            finally:
                os.chdir(old)
            self.assertEqual(
                sentinel.read_text(encoding="utf-8"), "external sentinel")
            self.assertEqual(code, 1)
            self.assertIn("Uninstall incomplete", out.getvalue())


class TestLocalFallbackLinkLikeSkills(_BaseInstallTest):
    """_run_local_fallback must refuse a junctioned or symlinked .skills."""

    def test_link_like_skills_refused_before_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside"
            outside.mkdir()
            src = root / "src"
            src.mkdir()
            (src / "SKILL.md").write_text("body", encoding="utf-8")
            work = root / "work"
            work.mkdir()
            try:
                create_directory_link(work / ".skills", outside)
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))
            old = os.getcwd()
            try:
                os.chdir(str(work))
                with patch.object(self.install.sys, "stdout",
                                  new_callable=io.StringIO) as out:
                    with self.assertRaises(SystemExit) as ctx:
                        self.install._run_local_fallback(src, False)
            finally:
                os.chdir(old)
            self.assertEqual(ctx.exception.code, 1)
            self.assertIn("Local installation failed", out.getvalue())
            self.assertEqual(list(outside.iterdir()), [])


class TestLocalSkillsPointingAtWorkingTree(_BaseInstallTest):
    """A .skills link to the working tree is refused by install and uninstall."""

    def _work_tree(self, tmp):
        work = Path(tmp) / "work"
        work.mkdir()
        (work / "SKILL.md").write_text("repo sentinel", encoding="utf-8")
        try:
            create_directory_link(work / ".skills", work)
        except OSError as exc:
            self.skipTest("directory links unavailable: " + str(exc))
        return work

    def test_install_refused_and_tree_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = self._work_tree(tmp)
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "SKILL.md").write_text("body", encoding="utf-8")
            old = os.getcwd()
            try:
                os.chdir(str(work))
                with patch.object(self.install.sys, "stdout",
                                  new_callable=io.StringIO) as out:
                    with self.assertRaises(SystemExit) as ctx:
                        self.install._run_local_fallback(src, False)
            finally:
                os.chdir(old)
            self.assertEqual(ctx.exception.code, 1)
            self.assertIn("Local installation failed", out.getvalue())
            self.assertIn("link-like .skills", out.getvalue())
            self.assertFalse((work / "complete-codebase-review").exists())
            self.assertTrue((work / "SKILL.md").exists())

    def test_uninstall_refused_and_tree_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = self._work_tree(tmp)
            old = os.getcwd()
            try:
                os.chdir(str(work))
                with patch.object(self.install, "get_target_dirs",
                                  return_value={}), \
                     patch("sys.argv", ["install.py", "--uninstall"]), \
                     patch.object(self.install.sys, "stdout",
                                  new_callable=io.StringIO) as out:
                    code = self.install.main()
            finally:
                os.chdir(old)
            self.assertEqual(code, 1)
            self.assertIn("Uninstall incomplete", out.getvalue())
            self.assertIn("link-like .skills", out.getvalue())
            self.assertTrue((work / "SKILL.md").exists())
            self.assertFalse((work / "complete-codebase-review").exists())

    def test_ancestor_target_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            sentinel = Path(tmp) / "sentinel.txt"
            sentinel.write_text("keep", encoding="utf-8")
            try:
                create_directory_link(work / ".skills", Path(tmp))
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))
            old = os.getcwd()
            try:
                os.chdir(str(work))
                # _validate_target_path rejects the escape on its own, so stub
                # it out (as the link-like check is stubbed) to keep the
                # resolved-ancestor guard the branch under test.
                with patch.object(self.install, "_is_link_like",
                                  return_value=False), \
                        patch.object(self.install, "_validate_target_path",
                                     side_effect=lambda path: path.resolve()):
                    with self.assertRaises(ValueError) as ctx:
                        self.install._resolve_local_skills()
            finally:
                os.chdir(old)
            self.assertIn("working directory or a parent", str(ctx.exception))
            self.assertTrue(sentinel.is_file())
            self.assertFalse((Path(tmp) / "complete-codebase-review").exists())

    def test_working_tree_target_is_refused_without_the_link_check(self):
        # The link-like rejection runs first; patch it off to keep the
        # cwd/ancestor guard exercised on its own.
        with tempfile.TemporaryDirectory() as tmp:
            work = self._work_tree(tmp)
            old = os.getcwd()
            try:
                os.chdir(str(work))
                with patch.object(self.install, "_is_link_like",
                                  return_value=False):
                    with self.assertRaises(ValueError) as ctx:
                        self.install._resolve_local_skills()
            finally:
                os.chdir(old)
            self.assertIn("working directory or a parent", str(ctx.exception))


class TestLocalSkillsPointingAtCheckoutChild(_BaseInstallTest):
    """A .skills link to a child of the checkout is refused, not followed."""

    def _work_tree(self, tmp):
        work = Path(tmp) / "work"
        child = work / "source"
        child.mkdir(parents=True)
        (child / "SKILL.md").write_text("source sentinel", encoding="utf-8")
        installed = child / "complete-codebase-review"
        installed.mkdir()
        (installed / "SKILL.md").write_text("installed sentinel",
                                            encoding="utf-8")
        try:
            create_directory_link(work / ".skills", child)
        except OSError as exc:
            self.skipTest("directory links unavailable: " + str(exc))
        return work, child

    def test_install_refused_and_tree_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, child = self._work_tree(tmp)
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "SKILL.md").write_text("body", encoding="utf-8")
            old = os.getcwd()
            try:
                os.chdir(str(work))
                with patch.object(self.install.sys, "stdout",
                                  new_callable=io.StringIO) as out:
                    with self.assertRaises(SystemExit) as ctx:
                        self.install._run_local_fallback(src, False)
            finally:
                os.chdir(old)
            self.assertEqual(ctx.exception.code, 1)
            self.assertIn("Local installation failed", out.getvalue())
            self.assertIn("link-like .skills", out.getvalue())
            self.assertTrue((child / "SKILL.md").exists())
            self.assertEqual(
                (child / "complete-codebase-review" / "SKILL.md").read_text(
                    encoding="utf-8"),
                "installed sentinel",
            )

    def test_uninstall_refused_and_tree_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, child = self._work_tree(tmp)
            old = os.getcwd()
            try:
                os.chdir(str(work))
                with patch.object(self.install, "get_target_dirs",
                                  return_value={}), \
                     patch("sys.argv", ["install.py", "--uninstall"]), \
                     patch.object(self.install.sys, "stdout",
                                  new_callable=io.StringIO) as out:
                    code = self.install.main()
            finally:
                os.chdir(old)
            self.assertEqual(code, 1)
            self.assertIn("Uninstall incomplete", out.getvalue())
            self.assertIn("link-like .skills", out.getvalue())
            self.assertTrue(
                (child / "complete-codebase-review" / "SKILL.md").exists())


class TestCredentialName(_BaseInstallTest):
    """Credential stores must never be copied into a skill directory."""

    MATCHES = (
        ".git-credentials", ".npmrc", ".pypirc", ".htpasswd",
        "foo.keystore", "bar.jks", "id_rsa", ".env.local", "server.pem",
        # The extension and local-override variants of the same word.
        ".envrc.local", ".direnv.local", "credentials.yaml", "secrets.json",
        "secret.yml", ".secrets", "netrc", ".env.production.local",
        # A deployment secrets file is named after its environment.
        "prod.env", "staging.env", "prod.env.local", "production.envrc",
        # A qualifier in front of the word does not change what it is.
        "aws-credentials.json", "db-secrets.yaml", "my_credentials.json",
        "env-config.yaml",
    )
    NON_MATCHES = (
        ".gitignore", "notes.txt", "README.md",
        # Words that only start like a credential word.
        "environment.py", "secretary.md", "credentialing.md", "envelope.md",
        "myenv.txt",
    )

    def test_credential_names_match(self):
        for name in self.MATCHES:
            with self.subTest(name=name):
                self.assertTrue(self.install._is_credential_name(name))

    def test_ordinary_names_do_not_match(self):
        for name in self.NON_MATCHES:
            with self.subTest(name=name):
                self.assertFalse(self.install._is_credential_name(name))


class TestMainEdgeCases(_BaseInstallTestWithArgv):
    """Edge-case tests for main()."""

    def test_target_install_permission_error_exits(self):
        with patch.object(self.install, "_validate_target_path",
                          return_value=Path("/resolved")), \
             patch.object(self.install, "copy_skill",
                           side_effect=PermissionError("denied")) \
             as mock_copy, \
             patch.object(self.install.sys, "stdout",
                           new_callable=io.StringIO) as mock_stdout:
            with patch("sys.argv", ["install.py", "--target", "/custom/dir"]):
                with self.assertRaises(SystemExit) as ctx:
                    self.install.main()
        self.assertEqual(ctx.exception.code, 1)
        output = mock_stdout.getvalue()
        self.assertIn("Install failed", output)

    def test_version_flag(self):
        with patch("sys.argv", ["install.py", "--version"]), \
             patch.object(self.install, "get_version",
                          return_value="9.9.9"), \
             patch.object(self.install, "copy_skill") as mock_copy, \
             patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.install.main()
        mock_copy.assert_not_called()
        output = mock_stdout.getvalue()
        self.assertIn("complete-codebase-review v9.9.9", output)

    def test_empty_target_dirs_uses_local_fallback(self):
        with patch.object(self.install, "get_target_dirs",
                          return_value={}), \
             patch.object(self.install, "copy_skill",
                          return_value=Path("/x")) as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=True), \
                 patch.object(Path, "read_text", return_value=""):
                self.install.main()

        mock_copy.assert_called_once()
        args, _ = mock_copy.call_args
        self.assertEqual(args[1], Path.cwd() / ".skills")

    def test_empty_target_dirs_dry_run(self):
        with patch.object(self.install, "get_target_dirs",
                          return_value={}), \
             patch.object(self.install, "copy_skill") as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=True), \
                 patch.object(Path, "read_text", return_value=""):
                with patch("sys.argv", ["install.py", "--dry-run"]):
                    self.install.main()
        mock_copy.assert_not_called()
        output = mock_stdout.getvalue()
        self.assertIn("[DRY-RUN] Would install to local directory", output)

    def test_auto_install_invalid_path(self):
        fake_dirs = {"Claude Code": Path("/home/user/../.claude/skills")}
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=True):
                result = self.install._run_auto_install(
                    Path("/src"), fake_dirs, dry_run=False
                )
        self.assertFalse(result)
        output = mock_stdout.getvalue()
        self.assertIn("Invalid target path", output)

    def test_one_agent_exists_one_missing_installs_partial(self):
        fake_dirs = {
            "Claude Code": Path("/home/user/.claude/skills"),
            "Cursor": Path("/home/user/.cursor/skills"),
        }
        existing_paths = {Path("/home/user/.claude")}
        fake_home = Path("/home/user").resolve()

        with patch.object(self.install, "get_target_dirs",
                          return_value=fake_dirs), \
             patch.object(self.install, "copy_skill",
                          return_value=Path("/installed")) as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout, \
             patch.object(Path, "home",
                          return_value=fake_home):
            with patch.object(Path, "exists", lambda p: p in existing_paths):
                self.install.main()

        self.assertEqual(mock_copy.call_count, 1)
        output = mock_stdout.getvalue()
        self.assertIn("Detected Claude Code", output)
        self.assertNotIn("Detected Cursor", output)
        self.assertNotIn("No existing global tool configurations", output)
        self.assertIn("Installation complete!", output)

    def test_all_agents_fail_and_local_fails_exits(self):
        fake_dirs = {
            "Claude Code": Path("/home/user/.claude/skills"),
        }

        with patch.object(self.install, "get_target_dirs",
                          return_value=fake_dirs), \
             patch.object(self.install, "copy_skill",
                          side_effect=PermissionError("no write")) \
             as mock_copy, \
             patch.object(self.install.sys, "stdout",
                          new_callable=io.StringIO) as mock_stdout:
            with patch.object(Path, "exists", return_value=False):
                with self.assertRaises(SystemExit) as ctx:
                    self.install.main()

        self.assertEqual(ctx.exception.code, 1)
        output = mock_stdout.getvalue()
        self.assertIn("Local installation failed", output)


class TestInternalFunctions(_BaseInstallTest):
    """Tests for previously uncovered internal helper functions."""

    def test_onerror_retries_after_chmod(self):
        mock_func = MagicMock()
        mock_chmod = MagicMock()
        with patch("install.os.chmod", mock_chmod):
            self.install._onerror(mock_func, "/some/path", None)
        mock_chmod.assert_called_once()
        args, kwargs = mock_chmod.call_args
        self.assertEqual(args[0], "/some/path")
        self.assertFalse(kwargs.get("follow_symlinks", True))
        mock_func.assert_called_once_with("/some/path")

    def test_onerror_handles_os_error(self):
        mock_func = MagicMock()
        with patch("install.os.chmod", side_effect=OSError("denied")):
            self.install._onerror(mock_func, "/some/path", None)
        mock_func.assert_called_once_with("/some/path")

    def test_onerror_fallback_on_not_implemented(self):
        mock_func = MagicMock()
        mock_chmod = MagicMock(side_effect=[NotImplementedError, None])
        with patch("install.os.chmod", mock_chmod), \
             patch("install.os.path.islink", return_value=False):
            self.install._onerror(mock_func, "/some/path", None)
        second_call = mock_chmod.call_args_list[1]
        self.assertEqual(second_call.args[0], "/some/path")
        self.assertNotIn("follow_symlinks", second_call.kwargs)

    def test_use_color_returns_false_when_no_tty(self):
        with patch.object(sys.stdout, "isatty", return_value=False):
            result = self.install._use_color()
        self.assertFalse(result)

    def test_use_color_returns_false_when_no_color_set(self):
        with patch.object(sys.stdout, "isatty",
                          return_value=True), \
             patch.dict(os.environ, {"NO_COLOR": "1"}, clear=True):
            result = self.install._use_color()
        self.assertFalse(result)

    def test_use_color_returns_true_when_tty_and_no_no_color(self):
        with patch.object(sys.stdout, "isatty",
                          return_value=True), \
             patch.dict(os.environ, {}, clear=True):
            result = self.install._use_color()
        self.assertTrue(result)

    def test_tool_skills_dir_uses_xdg_on_linux(self):
        fake_home = Path('/home/user').resolve()
        fake_xdg = fake_home / '.config'
        with patch("install.platform.system",
                   return_value="Linux"), \
             patch.dict(os.environ, {"XDG_CONFIG_HOME": str(fake_xdg)}, clear=True), \
             patch.object(Path, "home", return_value=fake_home):
            result = self.install._tool_skills_dir(fake_home, "opencode", xdg=True)
        self.assertEqual(result, fake_xdg / "opencode" / "skills")

    def test_tool_skills_dir_uses_home_on_non_linux(self):
        with patch("install.platform.system", return_value="Windows"):
            result = self.install._tool_skills_dir(
                Path("/home/user"), "opencode", xdg=True
            )
        self.assertEqual(result, Path("/home/user/.opencode/skills"))

    def test_env_config_dir_wins(self):
        fake_home = Path('/home/user').resolve()
        claude = fake_home / "claude-config"
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(claude)}, clear=True):
            result = self.install._tool_skills_dir(
                fake_home, "claude", env_names=("CLAUDE_CONFIG_DIR",)
            )
        self.assertEqual(result, claude / "skills")

    def test_env_config_dir_ignores_relative(self):
        fake_home = Path('/home/user').resolve()
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "relative"}, clear=True):
            result = self.install._tool_skills_dir(
                fake_home, "claude", env_names=("CLAUDE_CONFIG_DIR",)
            )
        self.assertEqual(result, fake_home / ".claude" / "skills")

    def test_validate_xdg_path_resolves_any_absolute(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            xdg = Path(tmpdir) / "xdg"
            xdg.mkdir()
            result = self.install._validate_xdg_path(xdg)
            self.assertIsNotNone(result)
            self.assertEqual(result, xdg.resolve())

    def test_validate_xdg_path_rejects_relative(self):
        result = self.install._validate_xdg_path(Path("relative/path"))
        self.assertIsNone(result)

    def test_validate_xdg_path_rejects_an_existing_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            file_path = Path(tmpdir) / "config.json"
            file_path.write_text("{}\n", encoding="utf-8")
            self.assertIsNone(self.install._validate_xdg_path(file_path))

    def test_validate_xdg_path_rejects_a_file_ancestor(self):
        # The override itself does not exist, but its parent is a file, so
        # the install can never create the directory below it.
        with tempfile.TemporaryDirectory() as tmpdir:
            file_path = Path(tmpdir) / "config.json"
            file_path.write_text("{}\n", encoding="utf-8")
            self.assertIsNone(
                self.install._validate_xdg_path(file_path / "child")
            )

    def test_remove_tree_removes_a_directory_link(self):
        # Windows refuses os.unlink on a junction or a directory symlink, so
        # the link must be removed through its reparse point and its target
        # left alone.
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            target = root / "target"
            target.mkdir()
            (target / "keep.txt").write_text("keep", encoding="utf-8")
            link = root / "link"
            try:
                create_directory_link(link, target)
            except OSError as exc:
                self.skipTest("directory links unavailable: " + str(exc))
            self.install._remove_tree(link)
            self.assertFalse(os.path.lexists(str(link)))
            self.assertTrue((target / "keep.txt").exists())

    def test_get_version_caches_result(self):
        self.install._VERSION_CACHE = None
        call_count = 0
        def _counting_read_version():
            nonlocal call_count
            call_count += 1
            return "1.0.0"
        with patch.object(self.install, "_read_version", side_effect=_counting_read_version):
            version1 = self.install.get_version()
            version2 = self.install.get_version()
        self.assertEqual(version1, version2)
        self.assertEqual(call_count, 1)
        self.install._VERSION_CACHE = None


class TestChecksumFunctions(unittest.TestCase):
    """Tests for _compute_sha256 and _verify_checksum functions."""

    def setUp(self):
        self.install = _import_install()

    def test_compute_sha256_returns_hex_string(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"test content")
            temp_path = f.name
        try:
            result = self.install._compute_sha256(Path(temp_path))
            self.assertEqual(len(result), 64)
            self.assertRegex(result, r'^[a-f0-9]+$')
        finally:
            Path(temp_path).unlink()

    def test_compute_sha256_consistent_hash(self):
        content = b"test content for hashing"
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(content)
            temp_path = f.name
        try:
            hash1 = self.install._compute_sha256(Path(temp_path))
            hash2 = self.install._compute_sha256(Path(temp_path))
            self.assertEqual(hash1, hash2)
        finally:
            Path(temp_path).unlink()

    def test_verify_checksum_returns_true_for_valid_hash(self):
        content = b"test content"
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(content)
            temp_path = f.name
        try:
            expected_hash = self.install._compute_sha256(Path(temp_path))
            result = self.install._verify_checksum(Path(temp_path), expected_hash)
            self.assertTrue(result)
        finally:
            Path(temp_path).unlink()

    def test_verify_checksum_returns_false_for_invalid_hash(self):
        content = b"test content"
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(content)
            temp_path = f.name
        try:
            invalid_hash = "0" * 64
            result = self.install._verify_checksum(Path(temp_path), invalid_hash)
            self.assertFalse(result)
        finally:
            Path(temp_path).unlink()

    def test_verify_checksum_raises_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            self.install._verify_checksum(Path("/nonexistent/file.txt"), "abc123")

    def test_verify_checksum_case_insensitive(self):
        content = b"test"
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(content)
            temp_path = f.name
        try:
            expected_hash = self.install._compute_sha256(Path(temp_path))
            upper_hash = expected_hash.upper()
            result = self.install._verify_checksum(Path(temp_path), upper_hash)
            self.assertTrue(result)
        finally:
            Path(temp_path).unlink()


class TestIsSha256(_BaseInstallTest):
    """Tests for the shared 64-hex checksum validator."""

    def test_accepts_lowercase_and_uppercase_hex(self):
        self.assertTrue(self.install._is_sha256("0" * 64))
        self.assertTrue(self.install._is_sha256("aB" * 32))

    def test_rejects_wrong_length(self):
        self.assertFalse(self.install._is_sha256(""))
        self.assertFalse(self.install._is_sha256("0" * 63))
        self.assertFalse(self.install._is_sha256("0" * 65))

    def test_rejects_non_hex_characters(self):
        self.assertFalse(self.install._is_sha256("g" * 64))
        self.assertFalse(self.install._is_sha256("0" * 63 + " "))


class TestChecksumFormatValidation(_BaseInstallTest):
    """--checksum rejects malformed input before any file is verified."""

    def test_invalid_checksum_format_exits_with_unchanged_message(self):
        bad_inputs = ["", "short", "xyz" * 30, "g" * 64]
        for bad in bad_inputs:
            with self.subTest(input=bad):
                with patch("sys.argv", ["install.py", "--checksum", bad]), \
                     patch("sys.stdout", new_callable=io.StringIO) as mock_stdout, \
                     patch.object(self.install, "_verify_checksum") as mock_verify:
                    with self.assertRaises(SystemExit) as ctx:
                        self.install.main()
                self.assertEqual(ctx.exception.code, 1)
                self.assertIn(
                    "Invalid checksum format (expected 64 hexadecimal characters)",
                    mock_stdout.getvalue(),
                )
                mock_verify.assert_not_called()


class TestMainEntryPoint(unittest.TestCase):
    """Tests for the if __name__ == '__main__' guard."""

    def test_main_entry_point(self):
        import subprocess
        script = str(Path(__file__).resolve().parent.parent / "install.py")
        result = subprocess.run(
            [sys.executable, script, "--version"],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("complete-codebase-review v", result.stdout)


class TestIgnoreSkillFiles(unittest.TestCase):
    """Installer copy filter drops artifacts and dev-only paths."""

    def test_skips_artifacts(self):
        install_mod = _import_install()
        names = [
            "SKILL.md", "install.py", "tools", "tests", "__pycache__",
            "x.pyc", "pkg.egg-info", ".coverage", ".git",
        ]
        kept = install_mod._ignore_skill_files(".", names)
        self.assertNotIn("SKILL.md", kept)
        for ignored in ("install.py", "tools", "tests", "__pycache__",
                        "x.pyc", "pkg.egg-info", ".coverage", ".git"):
            self.assertIn(ignored, kept)

    def test_keeps_runtime_content(self):
        install_mod = _import_install()
        names = ["SKILL.md", "karpathy-guidelines.md", "helpers", "skills", "ccr",
                 "LICENSE"]
        self.assertEqual(install_mod._ignore_skill_files(".", names), [])

    def test_skips_audit_and_coverage_artifacts(self):
        install_mod = _import_install()
        names = [
            "CCR_REPORT.md", "ARCH_QUALITY_FINDINGS.md", "coverage.json",
            "coverage_report.txt", "coverage_run.txt", ".gitmessage",
        ]
        kept = install_mod._ignore_skill_files(".", names)
        for name in names:
            self.assertIn(name, kept)

    def test_skips_foreign_skills_index(self):
        install_mod = _import_install()
        kept = install_mod._ignore_skill_files(
            ".", [".skills-index.json", "SKILL.md"]
        )
        self.assertIn(".skills-index.json", kept)
        self.assertNotIn("SKILL.md", kept)

    def test_skips_local_environments_and_build_output(self):
        install_mod = _import_install()
        names = [".venv", "venv", "node_modules", "build", "dist",
                 "htmlcov", ".mypy_cache", ".pytest_cache"]
        kept = install_mod._ignore_skill_files(".", names)
        for name in names:
            self.assertIn(name, kept)

    def test_skips_credential_variants(self):
        install_mod = _import_install()
        names = [".env.local", ".env.production", "credentials.json",
                 "credentials", ".aws", ".ssh",
                 "id_rsa", "id_rsa_work", "id_ed25519_personal",
                 "server.pem", "client.key", "SKILL.md"]
        kept = install_mod._ignore_skill_files(".", names)
        for name in names[:-1]:
            self.assertIn(name, kept)
        self.assertNotIn("SKILL.md", kept)

    def test_skips_installer_sidecar(self):
        install_mod = _import_install()
        kept = install_mod._ignore_skill_files(".", ["install.py.sha256"])
        self.assertIn("install.py.sha256", kept)

    def test_skips_symlinked_entries(self):
        install_mod = _import_install()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
            link = root / "deploy-notes.txt"
            try:
                link.symlink_to(root / ".env")
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation needs privilege here")
            kept = install_mod._ignore_skill_files(str(root), ["deploy-notes.txt"])
            self.assertIn("deploy-notes.txt", kept)

    def test_collects_credential_exclusions(self):
        install_mod = _import_install()
        names = [
            "secret-scanning.md", "env-setup.md", "secrets_manager.py",
            "SKILL.md",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in names:
                (root / name).write_text("x", encoding="utf-8")
            collected = []
            kept = install_mod._ignore_skill_files(
                str(root), names, collector=collected
            )
        self.assertEqual(
            [Path(path).name for path in collected],
            ["secret-scanning.md", "env-setup.md", "secrets_manager.py"],
        )
        for path in collected:
            self.assertIn(Path(path).name, kept)
        self.assertNotIn("SKILL.md", kept)


class TestCcrHint(unittest.TestCase):
    """The post-install hint explains how to run the bundled module."""

    def test_hint_covers_both_shells(self):
        install_mod = _import_install()
        buffer = io.StringIO()
        with patch("sys.stdout", buffer):
            install_mod._print_ccr_hint()
        text = buffer.getvalue()
        self.assertIn("PYTHONPATH", text)
        self.assertIn("PowerShell", text)
        self.assertIn("python -m ccr", text)


if __name__ == "__main__":
    unittest.main()
