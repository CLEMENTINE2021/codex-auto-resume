import base64
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import cc_switch as switch
import codex_auto_resume_gui as gui
import local_login as login
from test_local_login import sample_login


def managed(data, include_access=False):
    tokens = data["tokens"]
    entry = dict(chatgpt_account_id=tokens["account_id"], id_token=tokens["id_token"],
                 email=login.decode_jwt_payload(tokens["id_token"])["email"],
                 refresh_token="never-copy")
    if include_access:
        entry["access_token"] = tokens["access_token"]
    return entry


def change_claims(data, field, **updates):
    claims = login.decode_jwt_payload(data["tokens"][field])
    claims.update(updates)
    raw = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    data["tokens"][field] = "test." + raw + ".test"


class SwitchTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name).resolve()
        self.accounts = self.root / "codex_oauth_auth.json"
        self.stash = self.root / "codex-login-stash.json"
        self.active = self.root / "auth.json"
        self.alex = sample_login("alex")
        self.sam = sample_login("sam")
        self.lee = sample_login("lee")
        self.entries = dict(a=managed(self.alex), b=managed(self.sam), c=managed(self.lee))
        self.save_accounts()
        self.stash.write_text(json.dumps({"logins": {"saved": self.sam, "unmanaged": sample_login("old")}}))
        self.active.write_text(json.dumps(self.alex))

    def save_accounts(self):
        self.accounts.write_text(json.dumps({"accounts": self.entries}))

    def preview(self):
        return switch.preview_accounts(self.accounts, self.active)

    def save(self, selected):
        return switch.import_accounts(self.root, self.accounts, self.active, selected)

    def test_selection_and_reimport_share_local_home_and_keep_sources_private(self):
        files = [self.accounts, self.active, self.stash]
        before = [p.read_bytes() for p in files]
        rows = self.preview()
        self.assertEqual([bool(r["expires"]) for r in rows], [True, True, False])
        self.assertNotIn("token", json.dumps(rows))
        self.assertNotIn("never-copy", json.dumps(rows))
        homes, errors = self.save(rows[1:2])
        self.assertFalse(errors)
        self.assertEqual(len(homes), 1)
        sam = Path(homes[0])
        self.assertEqual(len(list(sam.parent.iterdir())), 1)
        copy = json.loads((sam / "auth.json").read_text())
        self.assertEqual(copy["tokens"]["access_token"], self.sam["tokens"]["access_token"])
        self.assertEqual(copy["tokens"]["refresh_token"], "")
        self.assertNotIn("OPENAI_API_KEY", copy)
        (sam / "history.jsonl").write_text("keep")
        alex = login.import_current(self.root, self.active, login.preview_import(self.active))
        self.assertEqual(self.save(rows[:2]), ([alex, str(sam)], []))
        self.assertEqual((sam / "history.jsonl").read_text(), "keep")
        self.assertEqual([p.read_bytes() for p in files], before)

    def test_confirm_rechecks_removed_changed_expired_and_unselected(self):
        rows = self.preview()
        del self.entries["b"]
        self.save_accounts()
        homes, errors = self.save(rows[:2])
        self.assertEqual(len(homes), 1)
        self.assertEqual(errors, [("sam@example.org", "import_changed")])
        self.active.write_text(json.dumps(sample_login("alex", seconds=8000)))
        self.assertEqual(self.save(rows[:1])[0], [])
        with patch.object(login.time, "time", return_value=rows[0]["expires"] + 9000):
            self.assertFalse(any(r["expires"] for r in self.preview()))
            self.assertFalse(self.save(rows[:1])[0])

    def test_handles_missing_or_corrupt_sources_and_ignores_unlisted_accounts(self):
        self.entries["bad"] = None
        self.entries["another"] = {"email": ["alex"], "chatgpt_account_id": {}}
        self.save_accounts()
        self.assertEqual(len(self.preview()), 3)
        self.stash.write_text("broken")
        self.active.write_text("null")
        self.assertFalse(any(r["expires"] for r in self.preview()))
        for malformed in ("[]", "null", "not json", '{"accounts": 7}'):
            self.accounts.write_text(malformed)
            self.assertEqual(self.preview(), [])
        self.accounts.unlink()
        self.assertEqual(self.preview(), [])

    def test_direct_entry_deduplicates_and_never_replaces_newer_login(self):
        self.entries["other"] = managed(sample_login("sam", seconds=9000), include_access=True)
        self.save_accounts()
        rows = self.preview()
        self.assertEqual(len(rows), 3)
        homes, _ = self.save(rows[1:2])
        target = Path(homes[0]) / "auth.json"
        saved = target.read_bytes()
        del self.entries["other"]
        self.save_accounts()
        self.assertEqual(self.save(self.preview()[1:2]), ([], [("sam@example.org", "import_older")]))
        self.assertEqual(target.read_bytes(), saved)

    def test_cannot_import_access_for_another_workspace_or_member(self):
        for claim in ({"https://api.openai.com/auth": {"chatgpt_account_id": "other"}},
                      {"https://api.openai.com/profile": {"email": "stranger@example.org"}},
                      {"sub": "someone-else"}):
            sam = sample_login("sam")
            change_claims(sam, "id_token", sub="sam")
            change_claims(sam, "access_token", **claim)
            self.stash.write_text(json.dumps({"logins": {"saved": sam}}))
            self.assertFalse(self.preview()[1]["expires"])

    def test_workspace_specific_managed_id_requires_same_subject(self):
        for field in ("id_token", "access_token"):
            change_claims(self.sam, field, sub="sam")
        self.entries["b"] = managed(self.sam)
        self.save_accounts()
        personal = sample_login("sam", workspace="personal")
        change_claims(personal, "id_token", sub="sam")
        self.sam["tokens"]["id_token"] = personal["tokens"]["id_token"]
        self.stash.write_text(json.dumps({"logins": {"saved": self.sam}}))
        homes, errors = self.save(self.preview()[1:2])
        self.assertFalse(errors)
        tokens = json.loads((Path(homes[0]) / "auth.json").read_text())["tokens"]
        self.assertEqual(tokens["id_token"], self.entries["b"]["id_token"])
        change_claims(self.sam, "id_token", sub="other")
        self.stash.write_text(json.dumps({"logins": {"saved": self.sam}}))
        self.assertFalse(self.preview()[1]["expires"])

    def test_dropdown_excludes_unimported_and_unusable_accounts(self):
        homes, errors = self.save(self.preview()[1:2])
        self.assertFalse(errors)
        missing = self.root / "missing"
        unreadable = self.root / "bad"
        unreadable.mkdir()
        (unreadable / "auth.json").write_text("broken")
        with patch.multiple(gui, CODEX_DIR=str(self.root), AUTH_JSON=str(self.active),
                            OAUTH_ACCOUNTS_FILE=str(self.accounts)):
            self.assertEqual([a["email"] for a in gui.account_catalog([])], ["alex@example.org"])
            linked = [str(missing), str(unreadable), *homes]
            self.assertEqual([a["email"] for a in gui.account_catalog(linked)],
                             ["alex@example.org", "sam@example.org"])
            expiry = self.preview()[1]["expires"]
            with patch.object(login.time, "time", return_value=expiry + 100):
                self.assertEqual(gui.account_catalog(linked), [])
            self.assertEqual(len(self.preview()), 3)
            self.assertTrue((Path(homes[0]) / "auth.json").is_file())

    def test_no_default_placeholder_for_logged_out_cli(self):
        self.active.unlink()
        with patch.multiple(gui, CODEX_DIR=str(self.root), AUTH_JSON=str(self.active),
                            find_codex_executable=lambda: "fake"), patch.object(gui.subprocess, "run") as cli:
            cli.return_value.returncode = 1
            self.assertEqual(gui.account_catalog([str(self.root / "gone")]), [])
            cli.return_value.returncode = 0
            self.assertEqual(gui.account_catalog([])[0]["source"], "default")
            self.assertEqual(cli.call_args.args[0], ["fake", "login", "status"])

    def test_saved_logins_survive_switch_without_a_stash_and_only_newer_login_updates(self):
        homes, errors = self.save(self.preview()[:2])
        self.assertFalse(errors)
        self.stash.unlink()
        self.active.write_text(json.dumps(self.lee))

        def read():
            return switch.preview_accounts(self.accounts, self.active, self.root, homes)

        rows = read()
        self.assertEqual([a["status"] for a in rows], ["switch_saved", "switch_saved", "switch_ready"])
        self.assertNotIn("token", json.dumps(rows))
        new, errors = self.save(rows + rows)
        self.assertFalse(errors)
        self.assertEqual(len(new), 1)
        homes.extend(new)
        self.active.write_text(json.dumps(sample_login("alex", seconds=7200)))
        rows = read()
        self.assertEqual([a["status"] for a in rows], ["switch_update", "switch_saved", "switch_saved"])
        self.assertEqual(self.save(rows), (homes[:1], []))
        self.assertTrue(all(a["status"] == "switch_saved" for a in read()))
        with patch.object(login.time, "time", return_value=rows[1]["expires"] + 2):
            self.assertEqual(read()[1]["status"], "switch_no_login")
        self.assertEqual(switch.preview_accounts(self.accounts, self.active, self.root, [])[1]["status"],
                         "switch_no_login")

    def test_one_account_per_workspace_regardless_of_login_source_and_case(self):
        homes, _ = self.save(self.preview()[:1])
        separate = self.root / "linked"
        separate.mkdir()
        (separate / "auth.json").write_text(json.dumps(sample_login("ALEX")))
        second = self.root / "other-workspace"
        second.mkdir()
        (second / "auth.json").write_text(json.dumps(sample_login("alex", workspace="other")))
        with patch.multiple(gui, CODEX_DIR=str(self.root), AUTH_JSON=str(self.active)):
            accounts = gui.account_catalog([*homes, *homes, str(separate), str(second)])
        self.assertEqual(len(accounts), 2)
        self.assertEqual(len(accounts[0]["profiles"]), 3)
        self.assertEqual(len(accounts[1]["profiles"]), 1)
        labels = gui.account_labels(accounts)
        self.assertIn("team", labels[0])
        self.assertIn("other", labels[1])
        self.assertEqual(gui.account_labels(accounts[:1]), ["ALEX@example.org  ·  plus"])

    def test_sync_from_provider_without_global_login_and_with_bad_database(self):
        self.active.unlink()
        self.stash.unlink()
        db = self.root / "cc-switch.db"
        connection = sqlite3.connect(db)
        try:
            connection.execute("CREATE TABLE providers (app_type, settings_config)")
            connection.executemany("INSERT INTO providers VALUES (?, ?)", [
                ("codex", '{"access_token":'),
                ("codex", json.dumps({"auth": self.sam})),
                ("codex", json.dumps({"auth": sample_login("alex", workspace="other")})),
                ("codex", json.dumps({"auth": sample_login("unlisted")})),
                ("claude", json.dumps({"auth": self.lee})),
            ])
            connection.commit()
        finally:
            connection.close()
        before = db.read_bytes()
        homes = switch.sync_accounts(self.root, self.accounts, self.active)
        self.assertEqual(len(homes), 1)
        target = Path(homes[0]) / "auth.json"
        self.assertEqual(login.preview_import(target)["email"], "sam@example.org")
        self.assertNotIn("never-copy", target.read_text())
        self.assertEqual(db.read_bytes(), before)
        db.write_bytes(b"not a database")
        self.active.write_text(json.dumps(self.lee))
        self.assertEqual(len(switch.sync_accounts(self.root, self.accounts, self.active)), 2)

    def test_sync_keeps_newer_login_and_limits_dispatch_to_one_existing_home(self):
        alex, sam = switch.sync_accounts(self.root, self.accounts, self.active)
        target = Path(alex) / "auth.json"
        previous = target.read_bytes()
        self.active.write_text(json.dumps(sample_login("alex", seconds=300)))
        self.stash.write_text(json.dumps({"logins": {"lee": self.lee}}))
        self.assertEqual(switch.sync_accounts(self.root, self.accounts, self.active, only_home=alex), [alex])
        self.assertEqual(target.read_bytes(), previous)
        self.assertEqual(len(list(target.parent.parent.iterdir())), 2)
        target.unlink()
        self.assertEqual(switch.sync_accounts(self.root, self.accounts, self.active, only_home=alex), [])
        self.assertFalse(target.exists())
        lee = login.import_directory(self.root, login.validate_login(self.lee))
        self.assertEqual(switch.sync_accounts(self.root, self.accounts, self.active,
                                              excluded=[alex, sam]), [str(lee)])
        self.assertFalse(target.exists())

    def test_sync_recovers_expired_snapshot_only_with_matching_new_access(self):
        homes = switch.sync_accounts(self.root, self.accounts, self.active)
        first = Path(homes[0]) / "auth.json"
        expiry = login.preview_import(first)["expires"]
        with patch.object(login.time, "time", return_value=expiry + 10):
            self.assertFalse(switch.sync_accounts(self.root, self.accounts, self.active))
            self.active.write_text(json.dumps(sample_login("alex", workspace="wrong")))
            self.assertFalse(switch.sync_accounts(self.root, self.accounts, self.active))
            self.active.write_text(json.dumps(sample_login("alex")))
            self.assertEqual(switch.sync_accounts(self.root, self.accounts, self.active), [homes[0]])
            self.assertGreater(login.preview_import(first)["expires"], expiry)

    @unittest.skipIf(sys.platform.startswith("linux") and not os.getenv("DISPLAY"), "Run with xvfb-run")
    def test_autosync_switches_without_losing_draft_and_respects_unlink_and_off(self):
        config = self.root / "config.json"
        with patch.multiple(gui, CONFIG_FILE=str(config), CODEX_DIR=str(self.root),
                            OAUTH_ACCOUNTS_FILE=str(self.accounts), AUTH_JSON=str(self.active),
                            load_recent_threads=lambda **kw: [], find_codex_executable=lambda: "fake"):
            root = gui.tk.Tk()
            app = gui.CodexAutoResumeApp(root)

            def settle():
                until = time.monotonic() + 4
                root.update()
                while app.pending_jobs:
                    time.sleep(.01)
                    root.update()
                    self.assertLess(time.monotonic(), until)

            def toggle():
                with patch.object(app.account_menu, "tk_popup"):
                    app.account_btn.invoke()
                app.account_menu.invoke(2)
                settle()

            try:
                app._new_task()
                settle()
                self.assertFalse(app.switch_sync.get())
                self.assertFalse(app.cfg["account_homes"])
                toggle()
                self.assertTrue(gui.load_config()["sync_cc_switch"])
                self.assertEqual(len(app.cfg["account_homes"]), 2)
                self.assertEqual(len(app.acc_combo["values"]), 2)
                with patch.object(gui, "sync_accounts") as sync:
                    app._watch_switch()
                    sync.assert_not_called()
                    self.assertFalse(app.switch_sync_running)
                app.message.insert("end", " draft")
                before = app.message.get("1.0", "end")
                sender = app._selected_account()["home"]
                self.assertTrue(sender)
                picker = app._import_switch()
                settle()
                self.assertEqual(picker.hint.cget("text"), app.t("switch_auto_hint"))
                self.active.write_text(json.dumps(self.lee))
                self.stash.unlink()
                app._watch_switch()
                settle()
                self.assertEqual(len(picker.saved), 3)
                picker.close()
                self.assertEqual(len(app.acc_combo["values"]), 3)
                self.assertEqual(app._selected_account()["home"], sender)
                self.assertEqual(app.message.get("1.0", "end"), before)
                sam = next(a["home"] for a in app.accounts if a["email"] == "sam@example.org")
                app._unlink_home(sam)
                settle()
                self.stash.write_text(json.dumps({"logins": {"sam": self.sam}}))
                app._watch_switch()
                settle()
                self.assertNotIn(sam, app.cfg["account_homes"])
                self.assertEqual(len(app.accounts), 2)
                self.assertTrue((Path(sam) / "auth.json").exists())
                app._select_home(sam)
                settle()
                self.assertFalse(app.cfg["switch_excluded"])
                toggle()
                self.assertFalse(gui.load_config()["sync_cc_switch"])
                self.assertEqual(len(app.accounts), 3)
                with patch.object(gui, "source_signature") as stat:
                    app._watch_switch()
                    stat.assert_not_called()
                self.assertNotIn("token", config.read_text())
            finally:
                app._on_close()

    @unittest.skipIf(sys.platform.startswith("linux") and not os.getenv("DISPLAY"), "Run with xvfb-run")
    def test_picker_refresh_cancel_multi_select_and_reopen(self):
        config = self.root / "config.json"
        with patch.multiple(gui, CONFIG_FILE=str(config), CODEX_DIR=str(self.root),
                            OAUTH_ACCOUNTS_FILE=str(self.accounts), AUTH_JSON=str(self.active),
                            load_recent_threads=lambda **kw: [], find_codex_executable=lambda: "fake"), \
             patch.object(gui.messagebox, "showwarning") as warning:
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
                with patch.object(app.account_menu, "tk_popup"):
                    app.account_btn.invoke()
                app.account_menu.invoke(1)
                settle()
                picker = root.grab_current()
                self.assertIsInstance(picker, gui.SwitchDialog)
                self.assertTrue(picker.action.instate(["disabled"]))
                self.assertEqual(picker.table.item("2", "values")[0], app.t("switch_no_login"))
                self.assertEqual(picker.hint.cget("text"), app.t("switch_hint"))
                picker.toggle("2")
                self.assertFalse(picker.checked)
                picker.select_btn.invoke()
                self.assertEqual(len(picker.checked), 2)
                picker.close()
                self.assertEqual(root.grab_current(), app.dialog)
                self.assertFalse(app.cfg["account_homes"])
                self.assertFalse((self.root / "auto-resume-accounts").exists())

                picker = app._import_switch()
                settle()
                picker.select_btn.invoke()
                picker.select_btn.invoke()
                self.assertFalse(picker.checked)
                x, y, w, h = picker.table.bbox("1")
                picker.table.event_generate("<Button-1>", x=x+w//2, y=y+h//2)
                self.assertEqual(len(picker.checked), 1)
                self.active.write_text(json.dumps(self.lee))
                picker.refresh_btn.invoke()
                settle()
                self.assertEqual(list(picker.rows), ["1", "2"])
                self.assertEqual(picker.table.item("2", "values")[0], app.t("switch_ready"))
                self.assertEqual(len(picker.checked), 1)
                picker.select_btn.invoke()
                picker.action.invoke()
                settle()
                self.assertEqual(root.grab_current(), app.dialog)
                self.assertEqual(len(app.cfg["account_homes"]), 2)
                self.assertEqual(app._selected_account()["email"], "sam@example.org")
                self.assertEqual(app._selected_account()["source"], "import")
                self.assertNotIn("token", config.read_text())
                picker = app._import_switch()
                settle()
                self.assertEqual(picker.table.item("1", "values")[0], app.t("switch_saved"))
                self.assertEqual(picker.table.item("2", "values")[0], app.t("switch_saved"))
                self.assertFalse(picker.rows)
                self.assertTrue(picker.action.instate(["disabled"]))
                self.active.write_text(json.dumps(self.alex))
                self.stash.unlink()
                picker.refresh_btn.invoke()
                settle()
                self.assertEqual(list(picker.rows), ["0"])
                self.assertEqual(picker.table.item("2", "values")[0], app.t("switch_saved"))
                picker.select_btn.invoke()
                picker.action.invoke()
                settle()
                self.assertEqual(len(app.cfg["account_homes"]), 3)
                self.assertEqual(len(app.acc_combo["values"]), 3)
                self.assertEqual(app.acc_combo.get(), "alex@example.org  ·  plus")
                warning.assert_not_called()
            finally:
                app._on_close()
