"""Use only throwaway locks, fake logins and local subprocesses."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import uuid

import codex_auto_resume_gui as gui
import session_locks as locks
from test_session_history import add_thread, scoped_login


class WriterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / ".git").mkdir()
        (self.home / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
        self.thread = str(uuid.uuid4())
        self.path = self.home / "thread-writer-locks" / (self.thread + ".lock")
        self.path.parent.mkdir()
        self.path.touch()
        self.owner = locks.Writer(99999999, 1, frozenset({self.path}), False)

    def release(self, locked=gui.is_thread_locked):
        return locks.release_writer(self.thread, (self.home,), locked)

    def test_desktop_detection_excludes_terminal_daemon(self):
        self.assertTrue(locks._desktop_server("/usr/lib/chatgpt/resources/codex", [b"app-server"]))
        self.assertTrue(locks._desktop_server("codex", [b"app-server", b"--mcp-launch-cwd"]))
        self.assertFalse(locks._desktop_server("codex", [b"app-server", b"--managed-daemon"]))
        self.assertFalse(locks._desktop_server("/usr/lib/chatgpt/resources/codex", [b"resume"]))

    def test_desktop_force_stop_rechecks_identity_instead_of_signalling_replacement(self):
        desktop = locks.Writer(99999999, 1, self.owner.locks, True, True)
        replacement = locks.Writer(99999999, 2, self.owner.locks, True, True)
        if not sys.platform.startswith("linux") or not hasattr(signal, "pidfd_send_signal"):
            self.skipTest("Linux pidfd")
        with patch.object(locks, "_GRACE", 0), patch.object(os, "pidfd_open", return_value=99), \
             patch.object(os, "close"), patch.object(signal, "pidfd_send_signal") as send, \
             patch.object(locks, "_owner", side_effect=[desktop, desktop, replacement]):
            self.assertEqual(self.release(lambda *_: True), "blocked")
            send.assert_called_once_with(99, signal.SIGTERM)

    @unittest.skipUnless(sys.platform.startswith("linux") and hasattr(signal, "pidfd_send_signal"), "Linux pidfd")
    def test_desktop_that_ignores_termination_must_release_before_success(self):
        desktop = locks.Writer(99999999, 1, self.owner.locks, True, True)
        signals = []
        with patch.object(locks, "_GRACE", 0), patch.object(os, "pidfd_open", return_value=99), \
             patch.object(os, "close"), patch.object(locks, "_owner", return_value=desktop), \
             patch.object(signal, "pidfd_send_signal", side_effect=lambda fd, sig: signals.append(sig)):
            self.assertEqual(self.release(lambda *_: signal.SIGKILL not in signals), "desktop_released")
        self.assertEqual(signals, [signal.SIGTERM, signal.SIGKILL])

    @unittest.skipUnless(sys.platform.startswith("linux") and hasattr(signal, "pidfd_send_signal"), "Linux pidfd")
    def test_shared_desktop_stops_once_then_two_account_workers_send_in_parallel(self):
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "zh"
        tasks = []
        for index, name in enumerate(("sam", "alex"), 1):
            account = self.home / name
            account.mkdir()
            (account / "auth.json").write_text(json.dumps(scoped_login(name, "team")))
            profile = gui.get_live_auth_info(str(account))
            tid = str(uuid.uuid4())
            rollout = add_thread(self.home, tid, "team", name, index)
            thread = dict(id=tid, cwd=str(self.home), owner=("team", name), shared_history=True,
                          rollout_path=str(rollout))
            tasks.append(gui.ScheduledTask(str(index), name, thread, name, 0, 0, 5, home=str(account),
                                           identity=gui.identity(profile)))
        app.cfg = {"account_homes": [t.home for t in tasks]}
        fake = self.home / "chatgpt" / "resources" / "codex"
        fake.parent.mkdir(parents=True)
        shutil.copy2(sys.executable, fake)
        script = """
import fcntl,signal,sys,time
files = [open(p, 'wb') for p in sys.argv[2:]]
for f in files:
    fcntl.flock(f, fcntl.LOCK_EX)
def slow_exit(*_):
    time.sleep(.25)
    sys.exit(0)
signal.signal(signal.SIGTERM, slow_exit)
print("ready", flush=True)
time.sleep(10)
"""
        paths = [self.path.with_name(t.thread["id"] + ".lock") for t in tasks]
        both = threading.Barrier(2)

        def send(command, **kwargs):
            task, = [t for t in tasks if t.thread["id"] == command[-2]]
            self.assertFalse(gui.is_thread_locked(task.thread["id"], self.home))
            self.assertEqual(kwargs["env"]["CODEX_HOME"], task.home)
            self.assertEqual(kwargs["env"]["CODEX_SQLITE_HOME"], str(self.home))
            self.assertEqual(kwargs["input"], task.text)
            both.wait(timeout=3)
            return subprocess.CompletedProcess([], 0)

        with subprocess.Popen([fake, "-c", script, "app-server", *paths], stdout=subprocess.PIPE,
                              env=dict(os.environ, PYTHONHOME=sys.base_prefix)) as child:
            try:
                self.assertEqual(child.stdout.readline(), b"ready\n")
                with patch.multiple(gui, CODEX_DIR=str(self.home), THREAD_LOCKS_DIR=str(self.path.parent),
                                    find_codex_executable=lambda: str(fake), send_desktop_notification=Mock()), \
                     patch.object(subprocess, "run", side_effect=send) as run, \
                     patch.object(signal, "pidfd_send_signal", wraps=signal.pidfd_send_signal) as stop, \
                     ThreadPoolExecutor(max_workers=2) as pool:
                    list(pool.map(app._run_task_worker, tasks))
                    self.assertEqual(run.call_count, 2)
                    self.assertEqual(stop.call_count, 1)
                    self.assertEqual(child.wait(timeout=1), 0)
                self.assertEqual([t.status for t in tasks], ["done", "done"])
                self.assertFalse(locks._STOPPING)
            finally:
                if child.poll() is None:
                    child.terminate()

    def test_ambiguous_multiple_homes_or_changed_owner_never_signalled(self):
        with patch.object(locks, "_terminate") as stop, patch.object(locks, "_owner") as identify:
            for owner, state in ((None, "blocked"),
                                 (locks.Writer(os.getpid(), 1, self.owner.locks, False), "blocked"),
                                 (locks.Writer(20, 1, self.owner.locks, True), "shared"),
                                 (locks.Writer(20, 1, self.owner.locks | {self.home / "b"}, False), "shared")):
                identify.return_value = owner
                self.assertEqual(self.release(lambda *_: True), state)
            self.assertEqual(locks.release_writer(self.thread, (self.home, self.home / "other"),
                                                  lambda *_: True), "blocked")
            self.assertEqual(locks.release_writer("../" + self.thread, (self.home,), lambda *_: True), "blocked")
            stop.assert_not_called()

    def test_no_launch_without_release_or_after_sender_change(self):
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "en"
        app.scheduler = Mock()
        account = {"email": "fake", "chatgpt_account_id": "user", "is_live": True}
        with patch.multiple(gui, find_codex_executable=lambda: "codex", send_desktop_notification=Mock()), \
             patch.object(gui, "release_writer") as release, patch.object(gui, "session_locked") as busy, \
             patch.object(gui, "get_live_auth_info") as login, patch.object(gui, "open_cli", return_value=None) as cli, \
             patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as send:
            for interactive in (False, True):
                for result, still_busy, after, expected in (
                        ("released", False, None, "account_error"), ("released", True, account, "failed"),
                        ("shared", True, account, "sending"),
                        ("released", False, account, "in_cli" if interactive else "done")):
                    task = gui.ScheduledTask("1", "fake", {"id": self.thread, "cwd": str(self.home)}, "hello",
                                             0, 0, 5, open_cli=interactive, identity=gui.identity(account))
                    task.status = "sending"
                    login.side_effect = [account, after]
                    release.return_value = result
                    busy.side_effect = [True, still_busy]
                    app._run_task_worker(task)
                    if result == "shared":
                        app.scheduler.wait_for_session.assert_called_with(task)
                    self.assertEqual(task.status, expected)
            cli.assert_called_once()
            send.assert_called_once()

    @unittest.skipUnless(sys.platform.startswith("linux") and hasattr(signal, "pidfd_send_signal"), "Linux pidfd")
    def test_pid_reuse_or_lock_transfer(self):
        changed = locks.Writer(self.owner.pid, 2, self.owner.locks, False)
        with patch.object(os, "pidfd_open", return_value=99), patch.object(os, "close"), \
             patch.object(locks, "_owner", return_value=changed), patch.object(signal, "pidfd_send_signal") as send:
            self.assertFalse(locks._terminate(self.owner, self.path))
            send.assert_not_called()

    @unittest.skipUnless(sys.platform.startswith("linux") and hasattr(signal, "pidfd_send_signal"), "Linux pidfd")
    def test_linux_real_kernel_lock_dedicated_shared_and_unrelated(self):
        script = """
import fcntl,sys,time
files = [open(p, 'rb') for p in sys.argv[1:] if p.endswith('.lock')]
for f in files:
    fcntl.flock(f, fcntl.LOCK_EX)
print("ready", flush=True)
time.sleep(10)
"""
        other = self.path.with_name(str(uuid.uuid4()) + ".lock")
        other.touch()
        fake = self.home / "codex"
        shutil.copy2(sys.executable, fake)
        for exe, extra, result in ((sys.executable, [], "blocked"), (fake, ["app-server"], "shared"),
                                   (fake, [other], "shared"), (fake, [], "released")):
            with self.subTest(mode=str(extra), state=result):
                with subprocess.Popen([exe, "-c", script, self.path, *extra], stdout=subprocess.PIPE,
                                      env=dict(os.environ, PYTHONHOME=sys.base_prefix)) as child:
                    try:
                        self.assertEqual(child.stdout.readline(), b"ready\n")
                        self.assertTrue(gui.is_thread_locked(self.thread, self.home))
                        self.assertEqual(self.release(), result)
                        if result == "released":
                            self.assertEqual(child.wait(timeout=2), -signal.SIGTERM)
                            self.assertFalse(gui.is_thread_locked(self.thread, self.home))
                            self.assertTrue(self.path.exists())
                        else:
                            self.assertIsNone(child.poll())
                    finally:
                        if child.poll() is None:
                            child.terminate()
