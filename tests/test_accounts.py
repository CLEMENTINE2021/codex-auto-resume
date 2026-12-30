import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import codex_auto_resume_gui as gui
import interactive_cli as cli
from test_local_login import sample_login


class AccountTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "account B"
        self.home.mkdir()
        self.auth = self.home / "auth.json"
        self.auth.write_text(json.dumps(sample_login("B", workspace="B")))
        self.account = gui.get_live_auth_info(str(self.home))
        self.app = object.__new__(gui.CodexAutoResumeApp)
        self.app.lang = "en"
        self.task = gui.ScheduledTask("1", "B", {"id": "s", "cwd": "."}, "hello", 0, 1, 5,
                                      home=str(self.home), identity=gui.identity(self.account))

    def test_session_reset_search_stays_inside_selected_home(self):
        sessions = self.home / "sessions"
        sessions.mkdir()
        outside = self.home.parent / "other.jsonl"
        for path, ts in ((outside, 500), (sessions / "b.jsonl", 200)):
            path.write_text(json.dumps({"rate_limits": {"limit_id": "codex", "plan_type": "plus",
                                                        "primary": {"resets_at": ts}}}))
        self.assertEqual(gui.detect_next_reset(outside, "plus", home=str(self.home))["resets_at"], 200)
        self.assertIsNone(gui.detect_next_reset(outside, "plus", True, home=str(self.home)))

    def test_missing_or_changed_login_blocks_every_attempt(self):
        with patch.object(gui, "find_codex_executable", return_value="codex"), \
             patch.object(gui, "send_desktop_notification"), patch.object(gui, "open_cli") as launch, \
             patch.object(gui, "session_locked", return_value=True), patch.object(gui, "release_writer") as stop, \
             patch.object(subprocess, "run") as send:
            self.auth.write_text(json.dumps(sample_login("A", workspace="A")))
            for interactive in (False, True):
                self.task.open_cli = interactive
                self.task.status = "sending"
                self.app._run_task_worker(self.task)
                self.assertEqual(self.task.status, "account_error")
                self.assertIn(self.task.status, gui.FINAL)
                if self.auth.exists():
                    self.auth.unlink()
            send.assert_not_called()
            launch.assert_not_called()
            stop.assert_not_called()

    def test_background_and_interactive_use_same_home_without_global_switch(self):
        inherited = {"CODEX_HOME": "A", "OPENAI_API_KEY": "placeholder", "CODEX_SQLITE_HOME": "A"}
        with patch.dict(os.environ, inherited), patch.object(gui, "find_codex_executable", return_value="codex"), \
             patch.object(gui, "is_thread_locked", return_value=False) as lock, \
             patch.object(gui, "send_desktop_notification"), patch.object(gui, "open_cli", return_value=None) as launch, \
             patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as send:
            self.app._run_task_worker(self.task)
            self.assertEqual(self.task.status, "done")
            env = send.call_args.kwargs["env"]
            self.assertEqual(env["CODEX_HOME"], str(self.home))
            self.assertNotIn("CODEX_SQLITE_HOME", env)
            self.assertNotIn("OPENAI_API_KEY", env)
            self.task.open_cli = True
            self.app._run_task_worker(self.task)
            self.assertEqual(self.task.status, "in_cli")
            self.assertEqual(launch.call_args.args[-1], env)
            self.assertEqual(lock.call_count, 2)
            lock.assert_called_with("s", str(self.home))
            self.assertEqual(os.environ["CODEX_HOME"], "A")
            self.assertEqual(os.environ["OPENAI_API_KEY"], "placeholder")

    def test_review_project_uses_task_home_without_message_or_trust_flags(self):
        self.app.root = None
        with patch.object(self.app, "_account_terminal") as launch, patch.object(gui.messagebox, "showerror") as error:
            self.app.open_task_project(self.task)
            launch.assert_called_once_with(str(self.home), ".", ["--no-daemon", "--cd", os.path.abspath(".")])
            self.auth.write_text(json.dumps(sample_login("A", workspace="A")))
            self.app.open_task_project(self.task)
            launch.assert_called_once()
            error.assert_called_once()

    def test_terminal_server_receives_explicit_account(self):
        env = cli.account_env({}, str(self.home))
        with patch.object(sys, "platform", "linux"), patch.object(cli, "_linux_terminal", return_value=["kitty"]), \
             patch.object(subprocess, "Popen") as spawn:
            spawn.return_value.wait.return_value = 0
            cli.open_cli("codex", self.task.thread, self.task.text, env)
            command = spawn.call_args.args[0]
            self.assertIn("CODEX_HOME=" + str(self.home), command)
            self.assertIn("--no-daemon", command)
            self.assertEqual(command[-3:], ["--", "s", "hello"])
        with patch.object(sys, "platform", "darwin"), patch.object(cli, "_mac_terminal") as mac:
            cli.launch_terminal("codex", ".", ["login"], env)
            self.assertIn("CODEX_HOME=" + str(self.home), mac.call_args.args[0])

    def test_same_workspace_different_users_are_not_identical(self):
        a = {"chatgpt_account_id": "workspace", "email": "first@example.org"}
        b = {"chatgpt_account_id": "workspace", "email": "second@example.org"}
        self.assertNotEqual(gui.identity(a), gui.identity(b))
        self.assertEqual(gui.identity(a), gui.identity(dict(a, email="FIRST@example.org")))
