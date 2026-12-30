import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import codex_auto_resume_gui as gui
import interactive_cli as cli


class InteractiveTests(unittest.TestCase):
    def setUp(self):
        self.thread = {"id": "session-123", "cwd": os.getcwd()}
        self.text = '--help "two words"\n继续 & $HOME | %PATH% ; \''
        self.args = ["resume", "--cd", self.thread["cwd"], "--", self.thread["id"], self.text]

    def test_launch_errors_or_occupied_session_never_send_in_background(self):
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "zh"
        app.scheduler = Mock()
        for busy, error in ((True, None), (False, OSError()), (False, subprocess.TimeoutExpired("open", 10))):
            task = gui.ScheduledTask("1", "test", self.thread, self.text, 0, 2, 5, open_cli=True)
            task.status = "sending"
            with self.subTest(busy=busy, error=error), \
                 patch.object(gui, "is_thread_locked", return_value=busy), \
                 patch.object(gui, "find_codex_executable", return_value="codex"), \
                 patch.object(gui, "open_cli", side_effect=error) as launch, \
                 patch.object(gui, "send_desktop_notification") as notify, \
                 patch.object(subprocess, "run") as background:
                app._run_task_worker(task)
                self.assertEqual(task.status, "failed")
                self.assertEqual(launch.call_count, 0 if busy else 1)
                notify.assert_called_once()
                app.scheduler.retry.assert_not_called()
                background.assert_not_called()

    def test_linux_terminal_argv_and_startup_failure(self):
        codex = os.path.abspath("my codex")
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, TERMINAL="kitty"), \
             patch.object(cli.shutil, "which", side_effect=lambda name: "/bin/kitty" if name == "kitty" else None), \
             patch.object(subprocess, "Popen") as spawn:
            spawn.return_value.wait.side_effect = subprocess.TimeoutExpired("kitty", 0.4)
            proc = cli.open_cli(codex, self.thread, self.text, {})
            self.assertIs(proc, spawn.return_value)
            spawn.assert_called_once_with(["/bin/kitty", codex, *self.args], cwd=os.getcwd(),
                                          env={}, start_new_session=True)
            spawn.return_value.wait.side_effect = None
            spawn.return_value.wait.return_value = 1
            with self.assertRaises(OSError):
                cli.open_cli(codex, self.thread, self.text, None)
            self.assertEqual(spawn.call_count, 2)

    def test_no_terminal_or_missing_project(self):
        with patch.object(sys, "platform", "linux"), patch.object(cli.shutil, "which", return_value=None), \
             patch.object(subprocess, "Popen") as spawn:
            with self.assertRaises(FileNotFoundError):
                cli.open_cli("codex", self.thread, self.text, None)
            with tempfile.TemporaryDirectory() as tmp:
                self.thread["cwd"] = os.path.join(tmp, "missing")
                with self.assertRaises(NotADirectoryError):
                    cli.open_cli("codex", self.thread, self.text, None)
            spawn.assert_not_called()

    def test_windows_exe_and_npm_shim_do_not_pass_text_to_cmd(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, "platform", "win32"), \
             patch.object(subprocess, "CREATE_NEW_CONSOLE", 16, create=True), \
             patch.object(subprocess, "Popen") as spawn:
            spawn.return_value.wait.return_value = 0
            folder = Path(tmp)
            exe = str(folder / "codex.exe")
            cli.open_cli(exe, self.thread, self.text, None)
            spawn.assert_called_with([exe, *self.args], cwd=os.getcwd(), env=None, creationflags=16)
            node = folder / "node.exe"
            node.touch()
            entry = folder / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
            entry.parent.mkdir(parents=True)
            entry.touch()
            cli.open_cli(str(folder / "codex.cmd"), self.thread, self.text, None)
            spawn.assert_called_with([str(node), str(entry), *self.args], cwd=os.getcwd(), env=None,
                                     creationflags=16)

    def test_mac_terminal_quotes_message_and_cleans_up(self):
        scripts = []
        exe = os.path.abspath("codex with spaces")

        def read_script(command, **kwargs):
            self.assertEqual(command[:3], ["/usr/bin/open", "-a", "Terminal"])
            path = Path(command[-1])
            scripts.append(path)
            contents = path.read_text(encoding="utf-8")
            self.assertEqual(shlex.split(contents.partition("\nexec ")[2]), [exe, *self.args])
            path.unlink()

        with patch.object(sys, "platform", "darwin"), patch.object(subprocess, "run", side_effect=read_script):
            cli.open_cli(exe, self.thread, self.text, None)
        self.assertEqual(len(scripts), 1)
        self.assertFalse(scripts[0].parent.exists())
