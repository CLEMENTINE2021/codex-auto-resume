import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import codex_auto_resume_gui as gui
import resume_provider
from local_login import identity, session_owner
from session_history import collect_sessions, other_local_sessions, read_threads, still_owned
from test_cc_switch import change_claims
from test_local_login import sample_login


def scoped_login(name, workspace):
    login = sample_login(name, workspace=workspace)
    for key in ("access_token", "id_token"):
        change_claims(login, key, **{"https://api.openai.com/auth": {
            "chatgpt_account_id": workspace, "chatgpt_user_id": name, "chatgpt_plan_type": "plus"}})
    return login


def add_thread(home, thread_id, workspace, user, when, source="user", archived=0):
    folder = home / "sessions"
    folder.mkdir(exist_ok=True)
    rollout = folder / (thread_id + ".jsonl")
    rollout.write_text('{}\n')
    db = sqlite3.connect(home / "state_5.sqlite")
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS threads(id PRIMARY KEY, cwd, title, updated_at,
                       rollout_path, source, archived, thread_source, creator_account_id, creator_user_id)""")
        db.execute("INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (thread_id, str(home), thread_id, when, str(rollout), "cli", archived, source, workspace, user))
        db.commit()
    finally:
        db.close()
    return rollout


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root / "shared"
        self.alt = self.root / "profile"
        self.main.mkdir()
        (self.main / ".git").mkdir()
        (self.main / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
        self.alt.mkdir()
        (self.main / "auth.json").write_text(json.dumps(scoped_login("alex", "team")))
        (self.alt / "auth.json").write_text(json.dumps(scoped_login("sam", "team")))
        self.config = self.root / "preferences.json"
        self.config.write_text(json.dumps(dict(account_homes=[str(self.alt)])))
        self.default_file = add_thread(self.main, "main", "team", "alex", 8)
        self.target = add_thread(self.main, "target", "team", "sam", 9)
        add_thread(self.main, "not-my-workspace", "other", "sam", 10)
        add_thread(self.main, "archived", "team", "sam", 11, archived=1)
        add_thread(self.main, "helper", "team", "sam", 12, source="subagent")
        add_thread(self.main, "legacy", None, None, 1)
        add_thread(self.main, "missing", "team", "sam", 3).unlink()
        add_thread(self.main, "outside", "team", "sam", 4).replace(self.root / "outside.jsonl")
        self.replace_path("outside", self.root / "outside.jsonl")
        scope = patch.multiple(gui, CODEX_DIR=str(self.main), STATE_DB=str(self.main / "state_5.sqlite"),
                               AUTH_JSON=str(self.main / "auth.json"), CONFIG_FILE=str(self.config),
                               THREAD_LOCKS_DIR=str(self.main / "thread-writer-locks"),
                               find_codex_executable=lambda: "codex", send_desktop_notification=lambda *a: None)
        scope.start()
        self.addCleanup(scope.stop)
        self.account = gui.get_live_auth_info(str(self.alt))
        self.app = object.__new__(gui.CodexAutoResumeApp)
        self.app.lang = "en"

    def replace_path(self, tid, path):
        db = sqlite3.connect(self.main / "state_5.sqlite")
        try:
            db.execute("UPDATE threads SET rollout_path=? WHERE id=?", (str(path), tid))
            db.commit()
        finally:
            db.close()

    def load(self):
        groups = gui.account_catalog([str(self.alt)])
        return collect_sessions(gui.account_profiles(groups), gui.load_recent_threads, str(self.main))

    def task(self, thread, interactive=False):
        return gui.ScheduledTask("1", "sam", thread, "continue", 0, 0, 5, home=str(self.alt),
                                 identity=identity(self.account), open_cli=interactive)

    def test_matches_both_user_and_workspace_and_keeps_legacy_local(self):
        self.assertEqual(session_owner(self.account), ("team", "sam"))
        rows = self.load()
        self.assertEqual([r["id"] for r in rows[None]], ["main", "legacy"])
        self.assertEqual([r["id"] for r in rows[str(self.alt)]], ["target"])
        add_thread(self.alt, "own", "team", "sam", 15)
        add_thread(self.alt, "wrong", "team", "alex", 99)
        self.assertEqual([r["id"] for r in self.load()[str(self.alt)]], ["own", "target"])
        with patch.object(gui, "load_accounts", return_value=[]):
            self.assertEqual([r["id"] for r in self.load()[str(self.alt)]], ["own", "target"])

    def test_same_account_gets_one_copy_even_when_active_login_switches(self):
        (self.main / "auth.json").write_text((self.alt / "auth.json").read_text())
        rows = self.load()
        self.assertEqual([r["id"] for r in rows[None]], ["legacy"])
        thread, = rows[str(self.alt)]
        self.assertTrue(thread["shared_history"])
        self.assertEqual(self.task(thread).session_key, (None, thread["id"]))
        self.assertTrue(still_owned(thread, self.account, str(self.main)))

    def test_limit_is_per_owner_and_old_schema_still_works(self):
        add_thread(self.main, "deleted", "team", "sam", 50).unlink()
        rows = read_threads(self.main / "state_5.sqlite", 1, [("team", "sam"), ("team", "alex")])
        self.assertEqual([r["id"] for r in rows], ["target", "main"])
        path = self.alt / "state_5.sqlite"
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE threads(id,cwd,title,updated_at,rollout_path,source,archived)")
        db.execute("INSERT INTO threads VALUES('old','.','old',1,null,'cli',0)")
        db.commit()
        db.close()
        self.assertEqual([r["id"] for r in self.load()[str(self.alt)]], ["target", "old"])
        self.assertFalse(read_threads(path, 10, recents=True))

    def test_recents_uses_desktop_names_and_activity_without_private_directories(self):
        add_thread(self.alt, "private", "team", "sam", 88)
        path = self.main / "state_5.sqlite"
        db = sqlite3.connect(path)
        db.execute("ALTER TABLE threads ADD COLUMN name")
        db.execute("ALTER TABLE threads ADD COLUMN recency_at")
        db.execute("UPDATE threads SET name='Renamed in desktop', recency_at=22 WHERE id='main'")
        db.commit()
        db.close()
        rows = read_threads(path, 150, recents=True)
        self.assertEqual([r["id"] for r in rows], ["main", "not-my-workspace", "target", "legacy"])
        self.assertEqual(rows[0]["title"], "Renamed in desktop")
        self.assertEqual(rows[0]["original_title"], "main")
        self.assertFalse(list(other_local_sessions(rows, {})))
        self.assertEqual([t["id"] for t in other_local_sessions(rows, self.account)],
                         ["main", "not-my-workspace", "legacy"])

    def test_cross_account_resume_requires_confirmed_sender_and_unchanged_source(self):
        rows = read_threads(self.main / "state_5.sqlite", 150, recents=True)
        others = list(other_local_sessions(rows, self.account))
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as send, \
             patch.object(gui, "open_cli", return_value=None) as launch:
            for row in others:
                self.assertFalse(still_owned(row, self.account, str(self.main)))
                denied = self.task(row)
                self.app._run_task_worker(denied)
                self.assertEqual(denied.status, "account_error")
                confirmed = dict(row, confirmed_for=session_owner(self.account))
                self.assertFalse(still_owned(confirmed, gui.get_live_auth_info(), str(self.main)))
                for interactive in (False, True):
                    task = self.task(confirmed, interactive)
                    self.app._run_task_worker(task)
                    self.assertEqual(task.status, "in_cli" if interactive else "done")
                    self.assertEqual(task.session_key, (None, row["id"]))
                    env = launch.call_args.args[-1] if interactive else send.call_args.kwargs["env"]
                    self.assertEqual(env["CODEX_HOME"], str(self.alt))
                    self.assertEqual(env["CODEX_SQLITE_HOME"], str(self.main))
                self.replace_path(row["id"], self.target)
                self.assertFalse(still_owned(confirmed, self.account, str(self.main)))
            self.assertEqual(send.call_count, len(others))
            self.assertEqual(launch.call_count, len(others))

    def test_recents_rechecks_creator_sender_and_other_profile_lock(self):
        rows = read_threads(self.main / "state_5.sqlite", 150, recents=True)
        row = next(t for t in other_local_sessions(rows, self.account) if t["id"] == "main")
        thread = dict(row, confirmed_for=session_owner(self.account))
        with patch.object(gui, "is_thread_locked", side_effect=lambda tid, home=None: home == "third"):
            self.assertTrue(gui.session_locked(thread, str(self.alt), ["third"]))
        self.assertFalse(still_owned(thread, dict(self.account, chatgpt_user_id="new"), str(self.main)))
        db = sqlite3.connect(self.main / "state_5.sqlite")
        db.execute("UPDATE threads SET creator_user_id='new' WHERE id='main'")
        db.commit()
        db.close()
        self.assertFalse(still_owned(thread, self.account, str(self.main)))

    @unittest.skipIf(resume_provider.tomllib is None, "Requires a TOML reader")
    def test_background_shared_trusted_home_outside_git_and_cwd_change(self):
        (self.main / ".git" / "HEAD").unlink()
        config = self.main / "config.toml"
        config.write_text(f'[projects.{json.dumps(str(self.main))}]\ntrust_level="trusted"\n')
        thread, = self.load()[str(self.alt)]
        task = self.task(thread)
        task.project = gui.task_project(thread, task.home)
        self.assertEqual(task.project.mode, "trusted")
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as send:
            self.app._run_task_worker(task)
            self.assertEqual(task.status, "done")
            self.assertEqual(send.call_args.args[0], ["codex", "exec", "resume",
                                                      "--skip-git-repo-check", "target", "-"])
            self.assertEqual(send.call_args.kwargs["env"]["CODEX_HOME"], str(self.alt))
            self.assertFalse((self.alt / "config.toml").exists())
            db = sqlite3.connect(self.main / "state_5.sqlite")
            db.execute("UPDATE threads SET cwd=? WHERE id='target'", (str(self.alt),))
            db.commit()
            db.close()
            self.app._run_task_worker(task)
            self.assertEqual(task.failure_reason, "history_changed")
            send.assert_called_once()

    def test_send_and_interactive_keep_login_separate_from_shared_index(self):
        target, = self.load()[str(self.alt)]
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as send, \
             patch.object(gui, "open_cli", return_value=None) as terminal:
            for interactive in (False, True):
                task = self.task(target, interactive)
                self.app._run_task_worker(task)
                self.assertEqual(task.status, "in_cli" if interactive else "done")
                env = terminal.call_args.args[-1] if interactive else send.call_args.kwargs["env"]
                self.assertEqual(env["CODEX_HOME"], str(self.alt))
                self.assertEqual(env["CODEX_SQLITE_HOME"], str(self.main))
            self.assertEqual(send.call_args.args[0][3], "target")
            self.assertEqual(terminal.call_args.args[1]["id"], "target")

    @unittest.skipIf(resume_provider.tomllib is None, "Requires a TOML reader")
    def test_missing_provider_in_cross_account_resume_uses_only_the_session_definition(self):
        db = sqlite3.connect(self.main / "state_5.sqlite")
        db.execute("ALTER TABLE threads ADD COLUMN model_provider TEXT DEFAULT 'custom'")
        db.commit()
        db.close()
        config = self.main / "config.toml"
        config.write_text('model_provider = "different"\n[model_providers.different]\nenv_key = "PRIVATE"\n'
                          '[model_providers.custom]\nname = "Chat \\"test\\""\nwire_api = "responses"\n'
                          'requires_openai_auth = true\nsupports_websockets = true\n')
        rows = read_threads(self.main / "state_5.sqlite", 150, recents=True)
        other = next(t for t in other_local_sessions(rows, self.account) if t["id"] == "main")
        thread = dict(other, confirmed_for=session_owner(self.account))
        self.assertEqual(thread["model_provider"], "custom")
        original = {p: p.read_bytes() for p in (config, self.alt / "auth.json", self.main / "auth.json")}
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as send, \
             patch("interactive_cli.launch_terminal", return_value=None) as terminal:
            self.app._run_task_worker(self.task(thread))
            self.app._run_task_worker(self.task(thread, True))
            argv = send.call_args.args[0]
            self.assertEqual(argv[:4], ["codex", "exec", "resume", "-c"])
            self.assertEqual(argv[-2:], ["main", "-"])
            self.assertEqual(send.call_args.kwargs["input"], "continue")
            flags = resume_provider.tomllib.loads(argv[4])
            self.assertEqual(flags, {"model_providers": {"custom": {
                "name": 'Chat "test"', "wire_api": "responses", "requires_openai_auth": True,
                "supports_websockets": True}}})
            cli_args = terminal.call_args.args[2]
            self.assertEqual(cli_args[:4], ["resume", "--no-daemon", "-c", argv[4]])
            self.assertEqual(cli_args[-3:], ["--", "main", "continue"])
            self.assertEqual(terminal.call_args.args[-1]["CODEX_HOME"], str(self.alt))
            self.assertEqual(send.call_args.kwargs["env"]["CODEX_SQLITE_HOME"], str(self.main))
        self.assertFalse((self.alt / "config.toml").exists())
        self.assertTrue(all(p.read_bytes() == data for p, data in original.items()))
        db = sqlite3.connect(self.main / "state_5.sqlite")
        db.execute("UPDATE threads SET model_provider='new' WHERE id='main'")
        db.commit()
        db.close()
        self.assertFalse(still_owned(thread, self.account, str(self.main)))

    @unittest.skipIf(resume_provider.tomllib is None, "Requires a TOML reader")
    def test_existing_provider_and_unrelated_settings_are_preserved(self):
        env = dict(CODEX_HOME=str(self.alt), CODEX_SQLITE_HOME=str(self.main))
        thread = dict(shared_history=True, model_provider="custom")
        original = self.main / "config.toml"
        sender = self.alt / "config.toml"
        original.write_text('[model_providers.custom]\nname="test"\nrequires_openai_auth=true\n')
        sender.write_text('[model_providers.local]\nname="different"\n')
        self.assertTrue(gui.resume_provider_args(thread, env))
        self.assertFalse(gui.resume_provider_args(dict(thread, shared_history=False), env))
        self.assertFalse(gui.resume_provider_args(thread, dict(env, CODEX_HOME=str(self.main))))
        self.assertFalse(gui.resume_provider_args(dict(thread, model_provider="openai"), env))
        for value in ('[model_providers.custom]\nname="sender"\n', 'invalid = ['):
            sender.write_text(value)
            self.assertFalse(gui.resume_provider_args(thread, env))
            self.assertEqual(sender.read_text(), value)

    def test_provider_never_forwards_secrets_endpoints_or_untrusted_keys(self):
        env = dict(CODEX_HOME=str(self.alt), CODEX_SQLITE_HOME=str(self.main))
        thread = dict(shared_history=True, model_provider="custom")
        config = self.main / "config.toml"
        for extra in ('env_key="TOKEN"', 'http_headers={Authorization="never-copy"}',
                      'experimental_bearer_token="never-copy"', 'base_url="https://example.org/"',
                      'supports_websockets="true"', 'wire_api="unknown"', 'badsyntax = {'):
            with self.subTest(extra=extra):
                config.write_text('[model_providers.custom]\nname="test"\nrequires_openai_auth=true\n' + extra)
                self.assertFalse(gui.resume_provider_args(thread, env))
        config.write_text('[model_providers."a.b"]\nname="test"\nrequires_openai_auth=true\n')
        self.assertFalse(gui.resume_provider_args(dict(thread, model_provider="a.b"), env))

    def test_missing_provider_is_a_specific_failure_and_is_not_retried(self):
        thread, = self.load()[str(self.alt)]
        task = self.task(thread)
        task.max_retries = 3
        self.app.scheduler = Mock()
        error = 'thread/resume failed: {"type":"modelProviderNotConfigured","modelProvider":"custom"}'
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", error)), \
             patch.object(gui, "send_desktop_notification") as notify:
            self.app._run_task_worker(task)
        self.assertEqual(task.status, "provider_error")
        self.assertIn(task.status, gui.FINAL)
        self.app.scheduler.retry.assert_not_called()
        self.assertIn("config.toml", notify.call_args.args[1])

    def test_changed_owner_or_occupied_source_never_dispatches(self):
        thread, = self.load()[str(self.alt)]
        with patch.object(subprocess, "run") as send, patch.object(gui, "open_cli") as terminal:
            with patch.object(gui, "is_thread_locked", side_effect=lambda tid, home=None: home is None):
                for interactive in (False, True):
                    task = self.task(thread, interactive)
                    self.app._run_task_worker(task)
                    self.assertEqual(task.status, "failed")
            db = sqlite3.connect(self.main / "state_5.sqlite")
            db.execute("UPDATE threads SET creator_user_id='alex' WHERE id='target'")
            db.commit()
            db.close()
            for interactive in (False, True):
                task = self.task(thread, interactive)
                self.app._run_task_worker(task)
                self.assertEqual(task.status, "account_error")
            send.assert_not_called()
            terminal.assert_not_called()

    def test_reset_uses_only_approved_session_files(self):
        event = json.dumps({"timestamp": "t", "rate_limits": {"limit_id": "codex", "primary": {"resets_at": 8}}})
        self.default_file.write_text(event)
        paths = (str(self.target),)
        self.assertIsNone(gui.detect_next_reset(str(self.target), None, home=str(self.alt), matched_paths=paths))
        self.target.write_text("x" * 1200000 + "\n" + event)
        result = gui.detect_next_reset(str(self.target), None, home=str(self.alt), matched_paths=paths)
        self.assertEqual(result["resets_at"], 8)

    @unittest.skipIf(sys.platform.startswith("linux") and not os.getenv("DISPLAY"), "Run with xvfb-run")
    def test_gui_restores_and_edits_the_selected_account_history(self):
        root = gui.tk.Tk()
        app = gui.CodexAutoResumeApp(root)

        def settle():
            limit = time.monotonic() + 4
            root.update()
            while app.pending_jobs:
                time.sleep(.01)
                root.update()
                self.assertLess(time.monotonic(), limit)

        try:
            app._new_task()
            settle()
            app.acc_combo.current(1)
            app.acc_combo.event_generate("<<ComboboxSelected>>")
            settle()
            self.assertEqual(app.history_scope.get(), "local")
            self.assertEqual([row["id"] for row in app.filtered_threads],
                             ["not-my-workspace", "target", "main", "legacy"])
            app.history_buttons["mine"].invoke()
            self.assertEqual([row["id"] for row in app.filtered_threads], ["target"])
            app.mode_buttons["timer"].invoke()
            app.add_btn.invoke()
            task = app.tasks["1"]
            self.assertEqual(task.home, str(self.alt))
            self.assertTrue(task.thread["shared_history"])
            app.edit_selected_task()
            settle()
            self.assertEqual(app._selected_thread()["id"], "target")
            self.assertEqual(app._selected_account()["home"], task.home)
        finally:
            app._on_close()

    @unittest.skipIf(sys.platform.startswith("linux") and not os.getenv("DISPLAY"), "Run with xvfb-run")
    def test_recents_keeps_sender_without_creator_label_or_confirmation(self):
        root = gui.tk.Tk()
        app = gui.CodexAutoResumeApp(root)

        def settle():
            limit = time.monotonic() + 5
            root.update()
            while app.pending_jobs or app.checking:
                time.sleep(.01)
                root.update()
                self.assertLess(time.monotonic(), limit)

        def event(resets):
            return json.dumps({"timestamp": "t", "rate_limits": {"limit_id": "codex", "plan_type": "plus",
                                                                    "primary": {"resets_at": resets}}})

        try:
            self.default_file.write_text(event(888))
            self.target.write_text(event(999))
            app._new_task()
            settle()
            app.search_var.set("main")
            self.assertEqual(app._selected_thread()["id"], "main")
            app.acc_combo.current(1)
            app.acc_combo.event_generate("<<ComboboxSelected>>")
            settle()
            self.assertEqual(app._selected_thread()["id"], "main")
            self.assertEqual(app._selected_thread()["owner"], ("team", "alex"))
            self.assertEqual(app._selected_thread()["resume_as"], ("team", "sam"))
            self.assertEqual(app.reset_info["resets_at"], 999)
            app.scope_check.invoke()
            settle()
            self.assertIsNone(app.reset_info)
            app.mode_buttons["timer"].invoke()
            self.assertTrue(app.id_label.cget("text").startswith(app.t("updated")))
            with patch.object(gui.messagebox, "askyesno") as confirm, \
                 patch.object(gui, "session_locked", return_value=True):
                app.add_btn.invoke()
                confirm.assert_not_called()
            task = app.tasks["1"]
            self.assertEqual(task.thread["confirmed_for"], ("team", "sam"))
            self.assertEqual(task.home, str(self.alt))
            for action in (app.edit_selected_task, app.duplicate_selected_task):
                action()
                settle()
                self.assertEqual(app._selected_thread()["id"], "main")
                self.assertEqual(app._selected_account()["home"], task.home)
                app._close_dialog()
        finally:
            app._on_close()
