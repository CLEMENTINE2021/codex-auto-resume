import base64
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import codex_auto_resume_gui as gui
import local_login as login


def sample_login(name="demo", seconds=3600, workspace="team"):
    def token(payload):
        raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        return "test." + raw + ".test"

    claims = {"https://api.openai.com/auth": {"chatgpt_account_id": workspace, "chatgpt_plan_type": "plus"}}
    return {"auth_mode": "chatgpt", "OPENAI_API_KEY": "do-not-import",
            "tokens": {"account_id": workspace, "refresh_token": "never-copy",
                       "id_token": token(dict(claims, email=name + "@example.org")),
                       "access_token": token(dict(claims, exp=int(time.time()) + seconds))}}


class LocalImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "auth.json"
        self.source.write_text(json.dumps(sample_login()))

    def save(self):
        info = login.preview_import(self.source)
        self.assertNotIn("token", json.dumps(info))
        return Path(login.import_current(self.root, self.source, info))

    def test_import_is_private_and_preserves_source_and_sessions_on_update(self):
        before = self.source.read_bytes()
        home = self.save()
        self.assertEqual(before, self.source.read_bytes())
        target = home / "auth.json"
        self.assertNotIn("never-copy", target.read_text())
        self.assertNotIn("do-not-import", target.read_text())
        self.assertEqual(json.loads(target.read_text())["tokens"]["refresh_token"], "")
        with patch.object(login.os, "replace") as replace:
            self.assertEqual(self.save(), home)
            replace.assert_not_called()
        if os.name != "nt":
            self.assertEqual(home.stat().st_mode & 0o077, 0)
            self.assertEqual(target.stat().st_mode & 0o077, 0)
        (home / "history.jsonl").write_text("demo")
        self.source.write_text(json.dumps(sample_login(seconds=7200)))
        self.assertEqual(self.save(), home)
        self.assertEqual((home / "history.jsonl").read_text(), "demo")
        self.assertEqual(login.login_info(self.root, target, str(home))["expires"],
                         login.preview_import(self.source)["expires"])
        self.source.write_text(json.dumps(sample_login("another")))
        self.assertNotEqual(self.save(), home)

    def test_changed_login_rejected_before_copy(self):
        info = login.preview_import(self.source)
        self.source.write_text(json.dumps(sample_login("another")))
        with self.assertRaisesRegex(login.ImportProblem, "import_changed"):
            login.import_current(self.root, self.source, info)
        self.assertFalse((self.root / "auto-resume-accounts").exists())

    def test_invalid_or_expired_login(self):
        expired = sample_login(seconds=-60)
        mismatched = sample_login()
        mismatched["tokens"]["account_id"] = "other"
        for data in ({}, None, {"auth_mode": "apikey"}, expired, mismatched,
                     {"tokens": {"account_id": "account", "id_token": "broken"}}):
            self.source.write_text(json.dumps(data))
            with self.assertRaises(login.ImportProblem):
                self.save()

    def test_write_failure_never_damages_existing_login_or_leaves_temporary_file(self):
        home = self.save()
        previous = (home / "auth.json").read_bytes()
        self.source.write_text(json.dumps(sample_login(seconds=9000)))
        with patch.object(login.os, "replace", side_effect=OSError("test")):
            with self.assertRaisesRegex(login.ImportProblem, "import_write"):
                self.save()
        self.assertEqual(list(home.iterdir()), [home / "auth.json"])
        self.assertEqual((home / "auth.json").read_bytes(), previous)
        (home / "auth.json").write_text(json.dumps(sample_login()))
        with self.assertRaisesRegex(login.ImportProblem, "import_conflict"):
            self.save()

    def test_expired_import_does_not_fall_back_to_current_login(self):
        home = self.save()
        info = login.preview_import(self.source)
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "en"
        task = gui.ScheduledTask("1", info["email"], {"id": "s", "cwd": "."}, "hello", 0, 1, 5,
                                 home=str(home), identity=gui.identity(info))
        with patch.object(gui, "CODEX_DIR", str(self.root)), patch.object(gui, "AUTH_JSON", self.source), \
             patch.object(gui, "find_codex_executable", return_value="codex"), \
             patch.object(gui, "send_desktop_notification"), patch.object(gui.subprocess, "run") as send, \
             patch.object(login.time, "time", return_value=info["expires"]):
            self.assertFalse(gui.get_live_auth_info(str(home))["is_live"])
            app._run_task_worker(task)
            self.assertEqual(task.status, "account_error")
            send.assert_not_called()

    @unittest.skipIf(sys.platform.startswith("linux") and not os.getenv("DISPLAY"), "Run with xvfb-run")
    def test_merged_sessions_keep_their_own_home_during_queue_edit_and_duplicate(self):
        home = str(self.save())
        alt = self.root / "alt"
        alt.mkdir()
        (alt / "auth.json").write_text(json.dumps(sample_login("alt")))
        config = self.root / "config.json"
        config.write_text(json.dumps({"account_homes": [home, str(alt)]}))
        first = dict(id="first", cwd=".", title="first", updated_at=1, rollout_path="")
        other = dict(first, id="private", title="private", updated_at=2)
        with patch.multiple(gui, CODEX_DIR=str(self.root), AUTH_JSON=str(self.source), CONFIG_FILE=str(config),
                            load_recent_threads=lambda home=None: [other] if home else [first],
                            is_thread_locked=lambda *a: False, detect_next_reset=lambda *args: None,
                            find_codex_executable=lambda: "fake"):
            root = gui.tk.Tk()
            app = gui.CodexAutoResumeApp(root)

            def settle():
                until = time.monotonic() + 4
                root.update()
                while app.pending_jobs:
                    time.sleep(.01)
                    root.update()
                    self.assertLess(time.monotonic(), until)

            try:
                app._new_task()
                settle()
                combo = app.acc_combo
                names = ("demo@example.org  ·  plus", "alt@example.org  ·  plus")
                self.assertEqual(tuple(combo["values"]), names)
                for i in [1, 0]:
                    combo.current(i)
                    combo.selection_range(0, "end")
                    combo.icursor("end")
                    combo.event_generate("<<ComboboxSelected>>")
                    settle()
                    self.assertEqual(combo.get(), names[i])
                    self.assertFalse(combo.selection_present())
                    self.assertEqual(combo.xview()[0], 0)
                    app.message.focus_set()
                    app.refresh_data()
                    settle()
                    self.assertEqual(combo.get(), names[i])
                self.assertEqual(app.filtered_threads, [other, first])
                app.mode_buttons["timer"].invoke()
                app.search_var.set("first")
                self.assertIsNone(app._selected_account()["home"])
                app.add_btn.invoke()
                self.assertIsNone(app.tasks["1"].home)
                app._new_task()
                settle()
                app.mode_buttons["timer"].invoke()
                app.search_var.set("private")
                self.assertEqual(app._selected_account()["home"], home)
                app.add_btn.invoke()
                self.assertEqual(app.tasks["2"].home, home)
                for task in app.tasks.values():
                    for duplicate in (False, True):
                        app._new_task(task, duplicate=duplicate)
                        settle()
                        self.assertEqual(app.acc_combo.get(), names[0])
                        self.assertEqual(app._selected_thread(), task.thread)
                        self.assertEqual(app._selected_account()["home"], task.home)
                        app._close_dialog()
            finally:
                app._on_close()

    @unittest.skipIf(sys.platform.startswith("linux") and not os.getenv("DISPLAY"), "Run with xvfb-run")
    def test_dialog_reuses_import_and_blocks_post_expiry_send(self):
        config = self.root / "config.json"
        thread = dict(id="s", cwd=".", title="demo", updated_at=1, rollout_path="")
        with patch.multiple(gui, CODEX_DIR=str(self.root), AUTH_JSON=str(self.source), CONFIG_FILE=str(config),
                            OAUTH_ACCOUNTS_FILE=str(self.root / "unused"),
                            load_recent_threads=lambda **kwargs: [thread], is_thread_locked=lambda *args: False,
                            detect_next_reset=lambda *args: None, find_codex_executable=lambda: "fake"), \
             patch.object(gui.messagebox, "askyesno", return_value=False) as confirm, \
             patch.object(gui.messagebox, "showwarning") as warn, patch.object(gui, "launch_terminal") as launch:
            root = gui.tk.Tk()
            app = gui.CodexAutoResumeApp(root)

            def settle():
                limit = time.monotonic() + 4
                while app.pending_jobs:
                    root.update()
                    time.sleep(.01)
                    self.assertLess(time.monotonic(), limit)
                root.update()

            try:
                app._new_task()
                settle()
                with patch.object(app.account_menu, "tk_popup"):
                    app.account_btn.invoke()
                app.account_menu.invoke(0)
                confirm.assert_called_once()
                self.assertFalse(app.cfg["account_homes"])
                self.assertFalse((self.root / "auto-resume-accounts").exists())
                confirm.return_value = True
                for _ in range(2):
                    app._import_local()
                    settle()
                    self.assertEqual(len(app.cfg["account_homes"]), 1)
                    self.assertEqual(app._selected_account()["source"], "import")
                self.assertNotIn("never-copy", config.read_text())
                self.assertNotIn("access_token", config.read_text())
                app.mode_buttons["timer"].invoke()
                app._preset(5, 0)
                app._preview()
                self.assertTrue(app.add_btn.instate(["disabled"]))
                self.assertEqual(app.dialog_time.cget("text"), app.t("import_too_late"))
                app.add_task_to_queue()
                self.assertFalse(app.tasks)
                app._preset(0, 1)
                app._preview()
                app.add_btn.invoke()
                self.assertEqual(app.tasks["1"].home, app.cfg["account_homes"][0])
                warn.assert_not_called()
                launch.assert_not_called()
            finally:
                app._on_close()
