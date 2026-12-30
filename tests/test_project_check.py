import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import codex_auto_resume_gui as gui
from project_check import ProjectCheck, check_project, project_args, tomllib


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.sender = root / "sender"
        self.original = root / "original"
        self.cwd = root / "Home.dir with spaces"
        for path in (self.sender, self.original, self.cwd):
            path.mkdir()
        (self.cwd / ".git").mkdir()

    def check(self):
        return check_project(self.cwd, self.sender, self.original)

    def set_trust(self, directory, level="trusted", path=None):
        (directory / "config.toml").write_text(
            f'[projects.{json.dumps(str(path or self.cwd))}]\ntrust_level = "{level}"\n', encoding="utf-8")

    @unittest.skipIf(tomllib is None, "Requires a TOML reader")
    def test_only_exact_shared_config_is_used_for_an_empty_git_directory(self):
        self.set_trust(self.original, path=self.cwd.parent)
        self.assertEqual(self.check().mode, "ask")
        self.set_trust(self.original)
        original = (self.original / "config.toml").read_bytes()
        self.assertEqual(check_project(self.cwd, self.sender).mode, "ask")
        checked = self.check()
        self.assertEqual(checked.mode, "trusted")
        self.assertEqual(project_args(checked, checked), ["--skip-git-repo-check"])
        self.assertEqual((self.original / "config.toml").read_bytes(), original)
        self.assertFalse((self.sender / "config.toml").exists())
        self.set_trust(self.sender, "untrusted")
        self.assertEqual(self.check().mode, "cli_untrusted")
        self.assertIsNone(project_args(self.check(), checked))
        self.set_trust(self.sender)
        self.set_trust(self.original, "untrusted")
        self.assertEqual(self.check().mode, "cli_untrusted")

    def test_one_task_approval_does_not_authorize_another_folder(self):
        checked = self.check()
        self.assertEqual(checked.mode, "ask")
        self.assertIsNone(project_args(checked, checked))
        approved = ProjectCheck(checked.directory, "approved")
        self.assertEqual(project_args(self.check(), approved), ["--skip-git-repo-check"])
        self.cwd.rename(self.cwd.with_name("old"))
        self.assertEqual(self.check().mode, "missing_project")
        self.cwd.mkdir()
        self.assertIsNone(project_args(self.check(), approved))

    def test_real_git_head_and_nested_worktree_need_no_extra_flags(self):
        self.assertEqual(check_project("", self.sender).mode, "missing_project")
        child = self.cwd / "nested"
        child.mkdir()
        (self.cwd / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
        self.assertEqual(project_args(check_project(child, self.sender), None), [])
        (child / ".git").write_text("gitdir: ../.git")
        self.assertEqual(project_args(check_project(child, self.sender), None), [])

    @unittest.skipIf(tomllib is None, "Requires a TOML reader")
    def test_revocation_or_broken_config_stops_before_terminating_a_writer(self):
        self.set_trust(self.original)
        project = self.check()
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "zh"
        with patch.multiple(gui, CODEX_DIR=str(self.original), find_codex_executable=lambda: "codex",
                            send_desktop_notification=lambda *a: None, session_locked=lambda *a: True), \
             patch.object(gui, "release_writer") as stop, patch.object(subprocess, "run") as run:
            for config, reason in (("", "cli_untrusted"), ("[projects", "cli_config")):
                (self.original / "config.toml").write_text(config)
                task = gui.ScheduledTask("1", "test", dict(id="demo", cwd=str(self.cwd)), "hello", 0, 2, 2,
                                          project=project)
                app._run_task_worker(task)
                self.assertEqual(task.failure_reason, reason)
            stop.assert_not_called()
            run.assert_not_called()
