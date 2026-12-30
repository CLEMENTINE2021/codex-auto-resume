import datetime
import json
import os
import string
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import codex_auto_resume_gui as gui
import i18n
from test_local_login import sample_login


class SchedulingTests(unittest.TestCase):
    def test_classic_font_preferences_and_fallbacks(self):
        self.assertEqual(gui.classic_families(["Arial", "Tahoma", "宋体", "Microsoft Sans Serif"], "UI"),
                         {"zh": "宋体", "en": "Tahoma"})
        self.assertEqual(gui.classic_families(["WenQuanYi Zen Hei Sharp", "Liberation Sans"], "UI"),
                         {"zh": "WenQuanYi Zen Hei Sharp", "en": "Liberation Sans"})
        self.assertEqual(gui.classic_families([], "UI"), {"zh": "UI", "en": "UI"})

    def test_display_fonts_use_installed_sans_and_monospace_faces(self):
        self.assertEqual(gui.display_families(["宋体", "微软雅黑", "Consolas"], "UI", "Fixed"),
                         ("微软雅黑", "Consolas"))
        self.assertEqual(gui.display_families(["Menlo", "PingFang SC"], "UI", "Fixed"),
                         ("PingFang SC", "Menlo"))
        self.assertEqual(gui.display_families([], "UI", "Fixed"), ("UI", "Fixed"))

    def test_now_uses_current_time(self):
        self.assertEqual(gui.target_time("now", 123.5), (123.5, None))

    def test_reset(self):
        self.assertEqual(gui.target_time("reset", 100, reset=150, delay=30), (180, None))
        self.assertEqual(gui.target_time("reset", 100), (None, "no_reset"))
        self.assertEqual(gui.target_time("reset", 100, reset=90, delay=30), (None, "expired"))
        self.assertEqual(gui.target_time("reset", 100, reset=150, delay=-1), (None, "invalid_buffer"))

    def test_countdown(self):
        stamp, error = gui.target_time("timer", 100.5, clock=(5, 0, 0))
        self.assertIsNone(error)
        self.assertEqual(gui.duration(stamp - 100.5), ("5", "00", "00"))
        self.assertEqual(gui.duration(86400), ("1", "00", "00", "00"))
        self.assertEqual(gui.duration(60), ("1", "00"))
        self.assertEqual(gui.duration(0.5), ("1",))
        self.assertEqual(gui.duration(-1), ("0",))
        for clock in ((0, 0, 0), (0, 60, 0), (-2, 0, 0)):
            self.assertEqual(gui.target_time("timer", 100, clock=clock), (None, "invalid_timer"))

    def test_local_date(self):
        stamp, error = gui.target_time("custom", 0, date="2032-02-29", clock=(8, 30, 5))
        self.assertIsNone(error)
        self.assertEqual(datetime.datetime.fromtimestamp(stamp), datetime.datetime(2032, 2, 29, 8, 30, 5))
        self.assertEqual(gui.target_time("custom", stamp, date="2032-02-29"), (None, "past"))
        self.assertEqual(gui.target_time("custom", 0, date="2026-02-29"), (None, "invalid_time"))

    def test_locale(self):
        for name, lang in (("zh_CN.UTF-8", "zh"), ("zh-Hant", "zh"), ("en_GB", "en"), ("fr", "en")):
            self.assertEqual(i18n.language_code(name), lang)
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {"LANGUAGE": "zh_TW:en"}):
            self.assertEqual(i18n.system_language(), "zh")
        with patch.object(sys, "platform", "darwin"), patch.object(subprocess, "check_output", return_value='(\n "zh-Hans-CN",\n "en"\n)'):
            self.assertEqual(i18n.system_language(), "zh")
        for key, pair in i18n.STRINGS.items():
            formats = [sorted((k, f, c) for _, k, f, c in string.Formatter().parse(text) if k is not None)
                       for text in pair]
            self.assertEqual(*formats, msg=key)

    def test_reset_file_cache_and_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "session.jsonl"
            def write(stamp):
                with log.open("a") as stream:
                    print(json.dumps({"timestamp": str(stamp), "payload": {"rate_limits": {
                        "limit_id": "codex", "plan_type": "plus", "primary": {"resets_at": stamp}
                    }}}), file=stream)
            write(100)
            info = gui.find_latest_reset_in_file(log, "plus")
            self.assertEqual(info["resets_at"], 100)
            self.assertIsNone(info["used_percent"])
            self.assertIsNone(gui.find_latest_reset_in_file(log, "pro"))
            write(200)
            self.assertEqual(gui.find_latest_reset_in_file(log, "plus")["resets_at"], 200)
            self.assertIsNone(gui.detect_next_reset(None, "plus", True))

    def test_remaining_quota_boundaries_and_missing_values(self):
        for used, left in ((0, 100), (80, 20), ("82.5", 17.5), (100, 0), (105, 0)):
            self.assertEqual(gui.remaining_percent(used), left)
        for used in (None, "", True, -1, "unknown", "nan", "inf"):
            self.assertIsNone(gui.remaining_percent(used))

    def test_success_creates_no_task_log_or_send_history(self):
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "zh"
        task = gui.ScheduledTask("1", "test", {"id": "fake", "cwd": "."}, "Hello", 0, 1, 0)
        with tempfile.TemporaryDirectory() as tmp, patch.object(gui, "CODEX_DIR", tmp), \
             patch.object(gui, "find_codex_executable", return_value="codex"), \
             patch.object(gui, "send_desktop_notification"), \
             patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            app._run_task_worker(task)
            run.assert_called_once()
            self.assertEqual(task.status, "done")
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_linux_bundle_restores_system_libraries_for_cli(self):
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "en"
        task = gui.ScheduledTask("1", "test", {"id": "test", "cwd": "."}, "hello", 0, 0, 0)
        task.attempts = 1
        with patch.object(sys, "platform", "linux"), patch.object(sys, "frozen", True, create=True), \
             patch.dict(os.environ, {"LD_LIBRARY_PATH": "/bundle:/original", "LD_LIBRARY_PATH_ORIG": "/original"}), \
             patch.object(gui, "find_codex_executable", return_value="codex"), \
             patch.object(gui, "send_desktop_notification"), \
             patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "")) as run:
            app._run_task_worker(task)
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["LD_LIBRARY_PATH"], "/original")
            self.assertNotIn("LD_LIBRARY_PATH_ORIG", env)
            self.assertEqual(os.environ["LD_LIBRARY_PATH"], "/bundle:/original")
            del os.environ["LD_LIBRARY_PATH_ORIG"]
            self.assertNotIn("LD_LIBRARY_PATH", gui.system_tool_env())
            sys.frozen = False
            self.assertIsNone(gui.system_tool_env())

@unittest.skipIf(sys.platform.startswith("linux") and not os.getenv("DISPLAY"), "Run with xvfb-run")
class UITests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "cfg.json"
        self.threads = [dict(id=i, title=i, cwd=".", updated_at=1, rollout_path=i) for i in ("alpha", "beta")]
        for key, value in dict(CONFIG_FILE=self.config, CODEX_DIR=tmp.name,
                               system_language=lambda: "zh",
                               load_accounts=lambda: [dict(key="default", email="Codex CLI", source="default",
                                                           plan_type="unknown", is_live=True)],
                               load_recent_threads=lambda: self.threads,
                               find_codex_executable=lambda: "fake", is_thread_locked=lambda _: False,
                               detect_next_reset=lambda *args: None).items():
            patcher = patch.object(gui, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.root = gui.tk.Tk()
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(args)
        self.app = gui.CodexAutoResumeApp(self.root)
        self.root.update()

    def tearDown(self):
        self.app._on_close()
        self.assertFalse(self.errors)

    def wait_until(self, condition):
        start = time.monotonic()
        while not condition():
            self.root.update()
            time.sleep(.01)
            self.assertLess(time.monotonic() - start, 5, self.errors)

    def language(self, code):
        self.app.language_var.set(code)
        self.app._language_changed()
        self.root.update()

    def test_poll_only_runs_while_background_work_is_pending(self):
        app = self.app
        self.wait_until(lambda: app.poll_id is None)
        results = []
        gate = threading.Event()
        app._background(lambda: gate.wait(3), results.append)
        app._background(lambda: 1, lambda n: app._background(lambda: n + 1, results.append))
        try:
            self.wait_until(lambda: results == [2])
            self.assertIsNotNone(app.poll_id)
            self.assertEqual(app.pending_jobs, 1)
        finally:
            gate.set()
        self.wait_until(lambda: app.poll_id is None)
        self.assertEqual(results, [2, True])
        self.assertEqual(app.pending_jobs, 0)

    def test_language_updates_shared_fonts_and_clears_cached_text_widths(self):
        app = self.app
        table = app.q_tree
        for lang in ("en", "zh", "en"):
            table.fit("small", "test label", 25)
            self.language(lang)
            self.assertEqual(table.fit.cache_info().currsize, 0)
            self.assertIs(table.small, app.small)
            self.assertIs(table.emphasis, app.emphasis)
            for face in (app.body, app.small, app.emphasis):
                self.assertEqual(face.cget("family"), app.families[lang])
            self.assertEqual(table.latin.cget("family"), app.families["en"])
            for face in (table.queue_time, app.ui.clock, *table.digits):
                self.assertEqual(face.cget("family"), app.number_family)
            for face in (table.queue_name, table.queue_text, table.queue_unit, app.ui.title):
                self.assertEqual(face.cget("family"), app.content_family)
            self.assertGreater(abs(table.digits[0].cget("size")), abs(app.emphasis.cget("size")))
            self.assertEqual(str(table.menu.cget("font")), str(app.body))
            app._new_task()
            self.assertEqual(str(app.message.cget("font")), str(app.body))
            app._close_dialog()

    def test_language_and_queue(self):
        app = self.app
        self.assertIsNone(app.dialog)
        app.new_btn.invoke()
        self.assertEqual(app.message.get("1.0", "end-1c"), "继续")
        app._close_dialog()
        self.language("en")
        app.new_btn.invoke()
        self.assertEqual(app.message.get("1.0", "end-1c"), "Continue")
        app.message.insert("end", " testing")
        self.root.update()
        app.mode.set("timer")
        app._show_mode()
        app._preset(5, 0)
        self.wait_until(lambda: app._selected_thread())
        app.search_var.set("beta")
        app.add_task_to_queue()
        self.language("auto")
        self.assertEqual(app.tasks["1"].thread["id"], "beta")
        self.assertEqual(app.tasks["1"].text, "Continue testing")
        self.assertIsNone(app.dialog)
        self.assertEqual(app.q_tree.body.itemcget("status", "text"), "等待中")
        app._new_task()
        self.assertEqual(app.message.get("1.0", "end-1c"), "Continue testing")
        app._close_dialog()
        app.cancel_btn.invoke()
        self.language("en")
        self.assertEqual(app.q_tree.rows, [])
        self.assertIsNone(app.q_tree.selected)
        self.assertFalse(app.tasks)
        self.assertEqual(app.lang, "en")


    def test_remaining_quota_is_localized_and_cleared_on_selection_change(self):
        app = self.app
        for lang, expected in (("zh", "剩余 20%"), ("en", "20% remaining")):
            self.language(lang)
            data = {"resets_at": time.time()+600, "used_percent": 80, "plan_type": "plus"}
            with patch.object(gui, "detect_next_reset", return_value=data):
                app._new_task()
                self.wait_until(lambda: app.reset_info is not None)
                self.assertEqual(app.quota_label.cget("text"), expected + "  ·  plus")
                data.pop("used_percent")
                app.search_var.set("beta")
                self.assertEqual(app.quota_label.cget("text"), "")
                self.wait_until(lambda: app.reset_info is not None)
                self.assertIn(app.t("quota_unknown"), app.quota_label.cget("text"))
                self.assertTrue(app.add_btn.instate(["!disabled"]))
                app.mode_buttons["timer"].invoke()
                self.assertEqual(app.quota_label.cget("text"), "")
                app._close_dialog()

    def test_stale_result_and_missing_reset(self):
        app = self.app
        started, release = threading.Event(), threading.Event()
        def slow(path, *args):
            if path == "alpha":
                started.set()
                release.wait(timeout=3)
                return {"resets_at": time.time()+100, "used_percent": 25, "plan_type": "plus"}
            return None
        with patch.object(gui, "detect_next_reset", slow):
            app._new_task()
            self.wait_until(started.is_set)
            app.search_var.set("beta")
            self.root.update()
            self.assertTrue(app.add_btn.instate(["disabled"]))
            release.set()
            self.wait_until(lambda: not app.checking)
            self.assertIsNone(app.reset_info)
            self.assertTrue(app.add_btn.instate(["disabled"]))
            app.mode_buttons["now"].invoke()
            self.assertTrue(app.add_btn.instate(["!disabled"]))
            app._close_dialog()

    def test_now_requires_confirmation_and_resets_on_new_task(self):
        app = self.app
        app._new_task()
        self.wait_until(lambda: app._selected_thread())
        app.buffer_var.set("invalid")
        app.mode_buttons["now"].invoke()
        self.assertEqual(app.add_btn.cget("text"), "确认发送")
        self.assertEqual(app.dialog_time.cget("text"), "立即发送")
        self.assertIsNone(app.scan_timer)
        self.assertFalse(app.tasks)
        app.search_var.set("no such thread")
        self.assertTrue(app.add_btn.instate(["disabled"]))
        app.search_var.set("alpha")
        app.mode_buttons["timer"].invoke()
        self.assertEqual(app.add_btn.cget("text"), "加入队列")
        app.mode_buttons["now"].invoke()
        with patch.object(app, "_run_task_worker") as worker:
            before = time.time()
            app.add_btn.invoke()
            self.wait_until(lambda: worker.called)
            worker.assert_called_once_with(app.tasks["1"])
            self.assertLessEqual(before, app.tasks["1"].target_ts)
            self.assertLessEqual(app.tasks["1"].target_ts, time.time())
        app._new_task()
        self.assertEqual(app.mode.get(), "reset")
        app._close_dialog()

    def test_edit_to_now_replaces_the_original_once(self):
        app = self.app
        self.language("en")
        old = self.add_timer("beta")
        app.edit_selected_task()
        self.wait_until(lambda: app._selected_thread())
        app.mode_buttons["now"].invoke()
        self.assertEqual(app.add_btn.cget("text"), "Confirm send")
        self.assertTrue(old.editing)
        app.mode_buttons["custom"].invoke()
        self.assertEqual(app.add_btn.cget("text"), "Save")
        app.mode_buttons["now"].invoke()
        with patch.object(gui, "send_desktop_notification"), \
             patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            app.add_btn.invoke()
            self.wait_until(lambda: app.tasks["1"].status == "done")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["fake", "exec", "resume", "beta", "-"])
            self.assertEqual(run.call_args.kwargs["input"], "Continuebeta")
            self.assertTrue(old.stopped)
            self.assertEqual(len(app.tasks), 1)

    def test_non_git_review_happens_before_queue_and_never_grants_global_trust(self):
        app = self.app
        folder = self.config.parent / "test project"
        folder.mkdir()
        self.threads[0]["cwd"] = str(folder)
        app.new_btn.invoke()
        self.wait_until(app._selected_thread)
        app.mode_buttons["timer"].invoke()
        with patch.object(gui.messagebox, "askyesno", side_effect=[False, True]) as review:
            app.add_btn.invoke()
            self.assertFalse(app.tasks)
            self.assertIsNotNone(app.dialog)
            self.assertIn(str(folder.resolve()), review.call_args.args[1])
            app.add_btn.invoke()
        self.assertEqual(app.tasks["1"].project.mode, "approved")
        self.assertFalse((self.config.parent / "config.toml").exists())

    def test_missing_directory_never_enters_queue(self):
        app = self.app
        self.threads[0]["cwd"] = str(self.config.parent / "gone")
        app.new_btn.invoke()
        self.wait_until(app._selected_thread)
        app.mode_buttons["timer"].invoke()
        with patch.object(gui.messagebox, "showwarning") as warning:
            app.add_btn.invoke()
            warning.assert_called_once()
            self.assertIn("gone", warning.call_args.args[1])
        self.assertFalse(app.tasks)
        self.assertIsNotNone(app.dialog)

    def test_open_cli_option_follows_task_and_preserves_background_defaults(self):
        app = self.app
        app.new_btn.invoke()
        self.wait_until(app._selected_thread)
        app.mode_buttons["timer"].invoke()
        self.root.update()
        self.assertFalse(app.open_cli_var.get())
        self.assertTrue(app.retry_fields.winfo_ismapped())
        size = app.message.winfo_height()
        app.retries.set("")
        app.open_cli_check.invoke()
        self.root.update()
        self.assertTrue(app.cli_hint.winfo_ismapped())
        self.assertFalse(app.retry_fields.winfo_ismapped())
        self.assertEqual(app.message.winfo_height(), size)
        app.add_btn.invoke()
        task = app.tasks["1"]
        self.assertTrue(task.open_cli)
        self.assertEqual(task.max_retries, gui.DEFAULT_CONFIG["max_retries"])
        self.assertEqual(app.queue_row(task, time.time(), {}).status, "cli_queued")
        app.duplicate_btn.invoke()
        self.assertTrue(app.open_cli_var.get())
        app._close_dialog()
        app.edit_btn.invoke()
        self.wait_until(app._selected_thread)
        self.assertTrue(app.open_cli_var.get())
        app.open_cli_check.invoke()
        app.add_btn.invoke()
        self.assertFalse(app.tasks["1"].open_cli)
        self.assertTrue(app.cfg["open_cli"])
        self.language("en")
        app.new_btn.invoke()
        self.assertTrue(app.open_cli_var.get())
        self.assertEqual(app.open_cli_check.cget("text"), "Open Codex CLI on send")
        app._close_dialog()

    def test_send_now_hands_off_once_and_can_clear_the_row(self):
        app = self.app
        app.new_btn.invoke()
        self.wait_until(app._selected_thread)
        app.mode_buttons["now"].invoke()
        app.open_cli_check.invoke()
        with patch.object(gui, "open_cli", return_value=None) as launch, \
             patch.object(gui, "send_desktop_notification"), \
             patch.object(subprocess, "run") as background:
            app.add_btn.invoke()
            self.wait_until(lambda: app.tasks["1"].status == "in_cli")
            task = app.tasks["1"]
            launch.assert_called_once_with("fake", task.thread, task.text, gui.system_tool_env())
            background.assert_not_called()
            app._render_queue()
            self.assertEqual(app.finished_ids(), ["1"])
            self.assertEqual(app.q_tree.body.itemcget("status", "text"), app.t("in_cli"))
            app.remove_finished_task()
            self.assertFalse(app.tasks)

    def test_language_config(self):
        self.language("en")
        self.app._on_close()
        self.assertEqual(gui.load_config()["language"], "en")
        self.root = gui.tk.Tk()
        self.app = gui.CodexAutoResumeApp(self.root)
        self.root.update()
        self.assertEqual(self.app.lang, "en")
        self.app._new_task()
        self.assertEqual(self.app.message.get("1.0", "end-1c"), "Continue")
        self.app._close_dialog()

    def test_order_navigation_and_cleanup(self):
        app = self.app
        for i in range(16):
            tid = str(i)
            task = gui.ScheduledTask(tid, "test", self.threads[0], "message",
                                     time.time() + (16-i)*100, 1, 5)
            app.tasks[tid] = task
        app.tasks["15"].status = "done"
        app._render_queue()
        self.root.update()
        table = app.q_tree
        self.assertEqual(table.rows[0].task_id, "14")
        self.assertEqual(table.rows[-1].task_id, "15")
        table._move("End", 1)
        self.assertGreater(table.offset, 0)
        table._move("Up", -1)
        self.assertEqual(table.selected, "0")
        app.cancel_selected_task()
        self.assertNotIn("0", app.tasks)
        self.assertIsNone(table.selected)
        self.assertEqual(len(table.rows), 15)
        app.clear_finished_tasks()
        self.assertIsNone(table.selected)
        self.assertEqual(len(table.rows), 14)
        table._move("Home", -1)
        self.assertEqual(table.selected, "14")
        self.assertEqual(table.offset, 0)

    def test_dialog_modes_and_cancel(self):
        app = self.app
        app._new_task()
        self.wait_until(lambda: app._selected_thread())
        app.mode.set("custom")
        app._show_mode()
        app.date.set("2020-01-01")
        self.assertTrue(app.add_btn.instate(["disabled"]))
        app.mode.set("timer")
        app._show_mode()
        app._preset(0, 1)
        self.assertTrue(app.add_btn.instate(["!disabled"]))
        app.message.insert("end", " draft")
        app._close_dialog()
        self.assertFalse(app.tasks)
        app._new_task()
        self.assertEqual(app.message.get("1.0", "end-1c"), "继续")
        app._close_dialog()

    def add_timer(self, name):
        app = self.app
        app._new_task()
        self.wait_until(lambda: app._selected_thread())
        app.search_var.set(name)
        app.mode.set("timer")
        app._show_mode()
        app.retries.set("2")
        app.retry_delay.set("45")
        app.only_selected_var.set(True)
        app.message.insert("end", name)
        app.add_btn.invoke()
        return app._selected_task()

    def test_toolbar_actions_follow_selection_and_task_state(self):
        app = self.app
        actions = (app.edit_btn, app.duplicate_btn, app.cancel_btn)
        self.assertTrue(all(button.instate(["disabled"]) for button in actions))
        task = self.add_timer("beta")
        self.assertTrue(all(button.instate(["!disabled"]) for button in actions))
        app.edit_btn.invoke()
        self.wait_until(app._selected_thread)
        self.assertIs(app.editing_task, task)
        app._close_dialog()
        task.status = "sending"
        app._render_queue()
        self.assertTrue(app.edit_btn.instate(["disabled"]))
        self.assertTrue(app.cancel_btn.instate(["disabled"]))
        app.duplicate_btn.invoke()
        self.wait_until(app._selected_thread)
        self.assertIsNone(app.editing_task)
        self.assertEqual(app.message.get("1.0", "end-1c"), task.text)
        app._close_dialog()
        task.status = "done"
        app._render_queue()
        self.assertTrue(app.edit_btn.instate(["!disabled"]))
        self.assertTrue(app.cancel_btn.instate(["disabled"]))
        app.q_tree.select(None)
        self.assertTrue(all(button.instate(["disabled"]) for button in actions))

    def test_time_modes_keep_editor_and_footer_in_place(self):
        app = self.app
        for language in ("zh", "en"):
            self.language(language)
            self.assertEqual(app.heading.itemcget("title", "text"), app.t("queue"))
            app.new_btn.invoke()
            self.wait_until(app._selected_thread)
            width, height = app.dialog.minsize()
            app.dialog.geometry(f"{width}x{height}")
            self.root.update()
            editor = app.message.winfo_rooty()
            footer = app.add_btn.winfo_rooty()
            self.assertLess(app.tree.winfo_rootx() + app.tree.winfo_width(), app.message.winfo_rootx())
            for mode, button in app.mode_buttons.items():
                with self.subTest(language=language, mode=mode):
                    button.invoke()
                    self.root.update()
                    self.assertTrue(button.instate(["selected"]))
                    self.assertEqual(app.message.winfo_rooty(), editor)
                    self.assertEqual(app.add_btn.winfo_rooty(), footer)
                    self.assertGreater(app.message.winfo_height(), app.body.metrics("linespace"))
                    for widget in app.fields.winfo_children():
                        self.assertTrue(widget.winfo_ismapped(), widget)
            app._close_dialog()

    def test_context_menu_enters_correct_row_and_updates_in_place(self):
        app = self.app
        first = self.add_timer("alpha")
        second = self.add_timer("beta")
        self.root.update()
        table = app.q_tree
        with patch.object(table.menu, "tk_popup") as popup:
            table.body.event_generate("<Button-3>", x=10, y=8)
            self.root.update()
            popup.assert_called_once()
            self.assertEqual(table.selected, first.task_id)
            self.assertEqual(table.menu.entrycget(0, "label"), "编辑任务")
        table.menu.invoke(0)
        self.wait_until(lambda: app._selected_thread())
        self.assertTrue(first.editing)
        self.assertEqual(app._selected_thread()["id"], "alpha")
        self.assertEqual(app.message.get("1.0", "end-1c"), "继续alpha")
        self.assertEqual(app.retries.get(), "2")
        self.assertEqual(app.retry_delay.get(), "45")
        self.assertTrue(app.only_selected_var.get())
        app.search_var.set("beta")
        app.message.insert("end", "\nEdited")
        app.retry_delay.set("21")
        app.add_btn.invoke()
        new = app.tasks[first.task_id]
        self.assertEqual(new.target_ts, first.target_ts)
        self.assertTrue(first.stopped)
        self.assertEqual(len(app.tasks), 2)
        self.assertIs(second, app.tasks[second.task_id])
        self.assertEqual(new.retry_delay, 21)
        self.assertEqual(second.retry_delay, 45)
        self.assertEqual(new.thread["id"], "beta")
        self.assertEqual(new.text, "继续alpha\nEdited")

    def test_edit_cancel_and_requeue(self):
        app = self.app
        task = self.add_timer("beta")
        self.language("en")
        self.assertEqual(app.q_tree.menu.entrycget(0, "label"), "Edit task")
        app.edit_selected_task()
        self.wait_until(lambda: app._selected_thread())
        app.message.insert("end", " changed")
        app.retry_delay.set("55")
        app._close_dialog()
        self.assertIs(app.tasks["1"], task)
        self.assertFalse(task.stopped or task.editing)
        self.assertEqual(task.text, "继续beta")
        self.assertEqual(app.cfg["retry_delay_seconds"], 45)
        app.scheduler.cancel(task)
        task.status = "failed"
        app._render_queue()
        app.edit_selected_task()
        self.wait_until(lambda: app._selected_thread())
        self.assertEqual(app.add_btn.cget("text"), "Requeue")
        app.mode.set("timer")
        app._show_mode()
        app._preset(1, 0)
        app.add_btn.invoke()
        self.assertEqual(len(app.tasks), 1)
        self.assertGreater(app.tasks["1"].target_ts, time.time() + 3500)

    def test_edit_settings_validation_and_dispatch_guard(self):
        app = self.app
        task = self.add_timer("alpha")
        app.edit_selected_task()
        self.wait_until(lambda: app._selected_thread())
        app.retries.set("999")
        with patch.object(gui.messagebox, "showwarning") as warn:
            app.add_btn.invoke()
            warn.assert_called_once()
        self.assertTrue(task.editing)
        task.target_ts = 0
        with patch.object(gui.messagebox, "askyesno", return_value=False) as ask:
            app._close_dialog()
            ask.assert_called_once()
        self.assertTrue(task.editing)
        app.scheduler.finish_edit(task, replace=True)
        app._close_dialog()
        task.status = "sending"
        app.edit_selected_task()
        self.assertIsNone(app.dialog)

    def test_edit_preserves_session_outside_recent_list_and_missing_account(self):
        app = self.app
        task = self.add_timer("beta")
        self.threads.pop()
        with patch.object(gui, "load_accounts", return_value=[]):
            app.edit_selected_task()
            self.wait_until(lambda: not app.pending_jobs)
            self.assertIsNone(app._selected_account())
            self.assertIsNone(app._selected_thread())
            self.assertTrue(app.add_btn.instate(["disabled"]))
            self.assertFalse(app.acc_combo["values"])
            self.assertEqual(task.account_key, "default")
        app.refresh_data()
        self.wait_until(app._selected_thread)
        self.assertEqual(app._selected_thread()["id"], "beta")
        app._close_dialog()

    def test_account_switch_loads_only_its_sessions_and_pins_home_on_copy_and_edit(self):
        app = self.app
        home = self.config.parent / "another profile"
        home.mkdir()
        (home / "auth.json").write_text(json.dumps(sample_login("second", workspace="second")))
        other = dict(self.threads[0], id="private", title="second session")
        with patch.object(gui, "load_recent_threads", side_effect=lambda **kw: [other] if kw else self.threads), \
             patch.object(gui, "is_thread_locked", return_value=False), \
             patch.object(gui.filedialog, "askdirectory", return_value=str(home)):
            first = self.add_timer("alpha")
            app._new_task()
            self.wait_until(app._selected_thread)
            app._link_home()
            self.wait_until(lambda: app._selected_thread() == other)
            self.assertEqual(app.filtered_threads, [other])
            self.assertEqual(app._selected_account()["home"], str(home.resolve()))
            app.mode_buttons["timer"].invoke()
            app.add_btn.invoke()
            second = app._selected_task()
            self.assertEqual(second.home, str(home.resolve()))
            self.assertEqual(second.identity, ("second", "second@example.org"))
            self.assertIsNone(first.home)
            self.assertIn(str(home.resolve()), gui.load_config()["account_homes"])
            for action in (app.duplicate_btn, app.edit_btn):
                action.invoke()
                self.wait_until(app._selected_thread)
                self.assertEqual(app._selected_thread(), other)
                self.assertEqual(app._selected_account()["home"], second.home)
                app.acc_combo.current(0)
                app.acc_combo.event_generate("<<ComboboxSelected>>")
                self.root.update()
                self.assertEqual(app.filtered_threads, self.threads)
                self.assertNotIn(other, app.filtered_threads)
                app._close_dialog()
            with patch.object(gui.messagebox, "showwarning") as warn:
                app._unlink_home(second.home)
                warn.assert_called_once()
                self.assertIn(second.home, app.cfg["account_homes"])

    def test_expiring_selection_clears_draft_target_and_reimport_restores_it(self):
        app = self.app
        root = self.config.parent.resolve()
        source = root / "auth.json"
        source.write_text(json.dumps(sample_login("sam")))
        info = gui.preview_import(source)
        home = gui.import_current(root, source, info)
        app.cfg["account_homes"] = [home]
        private = dict(self.threads[0], id="private", title="private")
        with patch.object(gui, "load_recent_threads", side_effect=lambda **kw: [private] if kw else self.threads), \
             patch.object(gui, "is_thread_locked", return_value=False):
            app._new_task()
            self.wait_until(app._selected_thread)
            app.mode_buttons["timer"].invoke()
            app.acc_combo.current(1)
            app.acc_combo.event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.assertEqual(app._selected_thread(), private)
            app.message.insert("end", " draft")
            self.root.after_cancel(app.tick_id)
            with patch.object(gui.time, "time", return_value=info["expires"]):
                app._tick()
                self.assertEqual(len(app.acc_combo["values"]), 1)
                self.assertNotIn("sam@", app.acc_combo.get())
                self.assertIsNone(app._selected_account())
                self.assertIsNone(app._selected_thread())
                self.assertTrue(app.add_btn.instate(["disabled"]))
                app.add_task_to_queue()
                self.assertFalse(app.tasks)
            source.write_text(json.dumps(sample_login("sam", seconds=7200)))
            self.assertEqual(gui.import_current(root, source, gui.preview_import(source)), home)
            app._select_home(home)
            self.wait_until(app._selected_thread)
            self.assertEqual(app._selected_thread(), private)
            self.assertEqual(app._selected_account()["home"], home)
            self.assertTrue(app.message.get("1.0", "end-1c").endswith(" draft"))
            self.assertEqual(app.cfg["account_homes"], [home])
            app.add_btn.invoke()
            task = app._selected_task()
            self.assertEqual(task.home, home)
            (Path(home) / "auth.json").unlink()
            for action in (app.edit_selected_task, app.duplicate_selected_task):
                action()
                self.wait_until(lambda: not app.pending_jobs)
                self.assertIsNone(app._selected_account())
                self.assertIsNone(app._selected_thread())
                self.assertTrue(app.add_btn.instate(["disabled"]))
                self.assertNotIn("sam@", str(app.acc_combo["values"]))
                app._close_dialog()
                self.assertEqual(task.home, home)
                self.assertEqual(task.thread, private)

    def test_dropdown_rechecks_removed_login_and_does_not_select_another_account(self):
        app = self.app
        home = self.config.parent / "separate"
        home.mkdir()
        auth = home / "auth.json"
        auth.write_text(json.dumps(sample_login("alice")))
        app.cfg["account_homes"] = [str(home)]
        with patch.object(gui, "load_recent_threads", return_value=self.threads), \
             patch.object(gui, "is_thread_locked", return_value=False):
            app._new_task()
            self.wait_until(app._selected_thread)
            app.acc_combo.current(1)
            app.acc_combo.event_generate("<<ComboboxSelected>>")
            self.root.update()
            auth.unlink()
            self.root.tk.call(app.acc_combo.cget("postcommand"))
            self.assertEqual(len(app.acc_combo["values"]), 1)
            self.assertIsNone(app._selected_account())
            self.assertEqual(app.acc_combo.get(), app.t("choose_account"))
            self.assertFalse(app.filtered_threads)
            app._close_dialog()

    def test_new_login_and_new_session_use_the_new_directory(self):
        app = self.app
        with patch.object(gui, "launch_terminal", return_value=None) as launch, \
             patch.object(gui, "load_recent_threads", return_value=[]), \
             patch.object(gui.filedialog, "askdirectory", return_value=str(self.config.parent)):
            app._new_task()
            self.wait_until(lambda: app.pending_jobs == 0)
            app._login_account()
            self.wait_until(lambda: app.pending_jobs == 0)
            self.assertIsNone(app._selected_account())
            self.assertEqual(len(app.accounts), 1)
            self.assertEqual(app.acc_combo.get(), app.t("login_needed"))
            self.assertTrue(app.add_btn.instate(["disabled"]))
            self.assertEqual(launch.call_args.args[2], ["login"])
            home = app.cfg["account_homes"][0]
            self.assertEqual(launch.call_args.args[3]["CODEX_HOME"], home)
            auth = Path(home) / "auth.json"
            auth.write_text(json.dumps(sample_login("ready")))
            app.refresh_data()
            self.wait_until(lambda: app.pending_jobs == 0)
            self.assertTrue(app._selected_account()["is_live"])
            app._new_session()
            self.wait_until(lambda: app.pending_jobs == 0)
            self.assertEqual(launch.call_args.args[2], ["--no-daemon", "--cd", str(self.config.parent)])
            self.assertEqual(launch.call_args.args[3]["CODEX_HOME"], home)
            app._unlink_home(home)
            self.wait_until(lambda: app.pending_jobs == 0)
            self.assertTrue(auth.is_file())
            self.assertNotIn(home, app.cfg["account_homes"])
            app._close_dialog()

    def test_only_replacement_reaches_cli_when_old_deadline_passes(self):
        app = self.app
        with patch.object(gui, "send_desktop_notification"), \
             patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            original = self.add_timer("alpha")
            app.edit_selected_task()
            original.target_ts = time.time() - 1
            self.wait_until(lambda: app._selected_thread())
            run.assert_not_called()
            app.mode.set("timer")
            app._show_mode()
            app._preset(0, 0)
            app.timer[2].set("1")
            app.message.delete("1.0", "end")
            app.message.insert("1.0", "new message")
            app.add_btn.invoke()
            self.wait_until(lambda: app.tasks["1"].status == "done")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["fake", "exec", "resume", "alpha", "-"])
            self.assertEqual(run.call_args.kwargs["input"], "new message")

    def test_popup_tracks_pointer_and_releases_grab_on_outside_click_or_escape(self):
        table = self.app.q_tree
        if table.tk.call("tk", "windowingsystem") == "aqua":
            self.skipTest("Uses the native macOS menu")
        self.add_timer("alpha")
        self.root.update()
        menu = table.menu
        for action in ("outside", "escape", "keyboard", "click"):
            with self.subTest(action=action), patch.object(self.root, "clipboard_clear"), \
                    patch.object(self.root, "clipboard_append") as copied:
                table.body.event_generate("<Button-3>", x=48, y=8)
                self.root.update()
                win = menu.popup
                self.assertEqual(win.grab_current(), win)
                self.assertEqual(win.winfo_rooty(), table.body.winfo_rooty()+8)
                self.assertEqual(win.winfo_rootx(), table.body.winfo_rootx()+48)
                if action == "outside":
                    win.event_generate("<ButtonPress-1>", x=-20, y=-20)
                elif action == "escape":
                    win.event_generate("<Escape>")
                elif action == "keyboard":
                    win.event_generate("<Up>")
                    self.assertEqual(menu.active_row, 4)
                    win.event_generate("<Up>")
                    self.assertEqual(menu.active_row, 2)
                    win.event_generate("<Return>")
                else:
                    menu.canvas.event_generate("<ButtonPress-1>", x=20, y=menu.rows[2]+5)
                    menu.canvas.event_generate("<ButtonRelease-1>", x=20, y=menu.rows[2]+5)
                self.root.update()
                self.assertIsNone(win.grab_current())
                self.assertFalse(win.winfo_ismapped())
                self.assertEqual(copied.call_count, int(action in ("keyboard", "click")))

    def test_popup_shadow_fits_screen_and_dismisses_without_running_commands(self):
        table = self.app.q_tree
        if table.tk.call("tk", "windowingsystem") == "aqua":
            self.skipTest("Uses the native macOS menu")
        self.add_timer("alpha")
        self.root.update()
        menu = table.menu
        table.body.event_generate("<Button-3>", x=48, y=8)
        menu.unpost()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        for side in ("right", "bottom"):
            with self.subTest(side=side), patch.object(menu, "invoke") as invoke:
                menu.tk_popup(sw-1, sh-1)
                self.root.update()
                win = menu.popup
                width, height = menu.panel_size
                self.assertEqual(win.winfo_width(), width + self.app.p(4))
                self.assertEqual(win.winfo_height(), height + self.app.p(5))
                self.assertEqual(win.winfo_rootx() + win.winfo_width(), sw)
                self.assertEqual(win.winfo_rooty() + win.winfo_height(), sh)
                x, y = (width+1, menu.rows[2]+5) if side == "right" else (20, height+1)
                menu.canvas.event_generate("<Motion>", x=x, y=y)
                self.assertIsNone(menu.active_row)
                menu.canvas.event_generate("<ButtonPress-1>", x=x, y=y)
                menu.canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
                self.root.update()
                invoke.assert_not_called()
                self.assertFalse(win.winfo_ismapped())
                self.assertIsNone(win.grab_current())

    def test_duplicate_cancel_and_remove_from_context_menu(self):
        app = self.app
        table = app.q_tree
        original = self.add_timer("beta")
        self.root.update()

        def popup():
            with patch.object(table.menu, "tk_popup") as show, patch.object(table.menu, "grab_release") as release:
                table.body.event_generate("<Button-3>", x=10, y=8)
                self.root.update()
                show.assert_called_once()
                release.assert_not_called()

        popup()
        self.assertEqual(table.menu.entrycget(1, "label"), "复制任务")
        self.assertEqual(table.menu.index("end"), 4)
        self.assertEqual(table.menu.entrycget(4, "label"), "取消任务")
        with patch.object(self.root, "clipboard_clear"), patch.object(self.root, "clipboard_append") as copy:
            table.menu.invoke(2)
            copy.assert_called_once_with(original.text)
        table.menu.invoke(1)
        self.wait_until(lambda: app._selected_thread())
        self.assertFalse(original.editing)
        self.assertEqual(app._selected_thread()["id"], original.thread["id"])
        self.assertEqual(app.message.get("1.0", "end-1c"), original.text)
        self.assertEqual(app.retry_delay.get(), "45")
        self.assertEqual(len(app.tasks), 1)
        app._close_dialog()
        self.assertEqual(len(app.tasks), 1)
        app.duplicate_selected_task()
        self.wait_until(lambda: app._selected_thread())
        app.mode_buttons["timer"].invoke()
        app._preset(1, 0)
        app.message.insert("end", " copy")
        app.add_btn.invoke()
        self.assertEqual(len(app.tasks), 2)
        self.assertEqual(app.tasks["2"].text, original.text + " copy")
        self.assertFalse(original.stopped)
        popup()
        table.menu.invoke(4)
        self.assertTrue(original.stopped)
        self.assertNotIn(original.task_id, app.tasks)
        self.assertEqual([row.task_id for row in table.rows], ["2"])
        self.assertEqual(app.tasks["2"].status, "waiting")
        app.scheduler.cancel(app.tasks["2"])
        app.tasks["2"].status = "done"
        app._render_queue()
        popup()
        self.assertEqual(table.menu.index("end"), 4)
        self.assertEqual(table.menu.entrycget(4, "label"), "移出队列")
        table.menu.invoke(4)
        self.assertFalse(app.tasks)

    def test_failure_reason_available_without_persisting_a_log(self):
        app = self.app
        task = self.add_timer("beta")
        self.assertTrue(app.scheduler.cancel(task))
        task.status = "failed"
        task.failure_reason = "cli_auth"
        app._render_queue()
        self.root.update()
        body = app.q_tree.body
        self.assertEqual(body.itemcget("warning", "text"), app.t("view_error"))
        with patch.object(gui.messagebox, "showerror") as error:
            body.event_generate("<Button-1>", x=body.winfo_width()-10, y=10)
            self.assertIn("登录失效", error.call_args.args[1])
        self.assertFalse(self.root.bind("<Control-l>"))
        self.assertFalse(list(self.config.parent.glob("auto_resume_events*")))

    def test_bulk_cleanup_only_clears_tasks_finished_before_popup(self):
        app = self.app
        table = app.q_tree
        for i, status in enumerate(("waiting", "done", "failed"), start=1):
            task = gui.ScheduledTask(str(i), "test", self.threads[0], "message",
                                     time.time() + i * 100, 1, 5)
            task.status = status
            app.tasks[task.task_id] = task
        app._render_queue()
        self.root.update()
        with patch.object(table.menu, "tk_popup"):
            table.body.event_generate("<Button-3>", x=10, y=8)
            self.assertEqual(table.menu.index("end"), 4)
            table.body.event_generate("<Button-3>", x=10, y=table.row_height + 8)
            self.assertEqual(table.menu.entrycget(5, "label"), "清理全部已结束任务（2）")
            app.tasks["1"].status = "done"
            app._render_queue()
            table.menu.invoke(5)
        self.assertEqual(list(app.tasks), ["1"])
        self.assertEqual([row.task_id for row in table.rows], ["1"])

    def test_cancel_removes_retries_but_never_hides_in_flight_send(self):
        app = self.app
        task = self.add_timer("alpha")
        task.status = "sending"
        app.cancel_selected_task()
        self.assertIn(task.task_id, app.tasks)
        self.assertFalse(task.stopped)
        task.status = "retrying"
        app.cancel_selected_task()
        self.assertTrue(task.stopped)
        self.assertFalse(app.tasks)
        self.assertFalse(app.q_tree.rows)
        self.assertEqual(app.finished_ids(), [])

    def test_busy_warning_shares_the_status_column_and_keeps_failures_distinct(self):
        app = self.app
        table = app.q_tree
        canvas = table.body
        now = time.time()
        for tid in ("1", "2"):
            app.tasks[tid] = gui.ScheduledTask(tid, "test", self.threads[0], "msg", now+120, 1, 5)
        app.tasks["2"].status = "failed"
        with patch.object(gui, "is_thread_locked", return_value=True):
            for lang in ("zh", "en"):
                self.language(lang)
                self.assertEqual(len(table.heads), 5)
                self.assertEqual(table.heads[-1].cget("text"), app.t("status"))
                table.widths[2] += table.widths[-1] - table.minimums[-1]
                table.widths[-1] = table.minimums[-1]
                table._position_headers()
                status, failed = canvas.find_withtag("status")
                warning, blank = canvas.find_withtag("warning")
                self.assertEqual(canvas.itemcget(status, "text"), app.t("waiting"))
                self.assertEqual(canvas.itemcget(warning, "text"), app.t("lock_title"))
                self.assertEqual(canvas.itemcget(blank, "text"), "")
                self.assertEqual(canvas.itemcget(failed, "text"), app.t("failed"))
                self.assertEqual(canvas.itemcget(failed, "fill"), table.alert)
                self.assertEqual(canvas.itemcget(warning, "fill"), table.alert)
                self.assertNotEqual(canvas.itemcget(status, "fill"), table.alert)
                self.assertLess(canvas.coords(status)[1], canvas.coords(warning)[1])
                for item in (status, warning, failed, "warning_icon"):
                    left, _, right, _ = canvas.bbox(item)
                    self.assertGreaterEqual(left, sum(table.widths[:-1]))
                    self.assertLessEqual(right, sum(table.widths))

    def test_status_icons_follow_state_without_rebuilding_rows(self):
        app = self.app
        table = app.q_tree
        canvas = table.body
        task = gui.ScheduledTask("1", "test", self.threads[0], "msg", time.time()+120, 1, 5)
        app.tasks["1"] = task
        app._render_queue()
        items = canvas.find_all()
        icons = set()
        for state in ("waiting", "editing", "sending", "retrying", "done", "failed"):
            task.editing = state == "editing"
            task.status = "waiting" if task.editing else state
            app._render_queue()
            self.assertEqual(canvas.find_all(), items)
            self.assertEqual(canvas.itemcget("status", "text"), app.t(state))
            self.assertEqual(canvas.itemcget("warning", "state"), "hidden")
            self.assertEqual(canvas.itemcget("warning", "text"), "")
            image = canvas.itemcget("status_icon", "image")
            self.assertEqual(image, str(table.icons[state]))
            self.assertLess(canvas.bbox("status_icon")[2], canvas.bbox("status")[0])
            icons.add(image)
        self.assertEqual(len(icons), 6)

    def test_lock_changes_preserve_selection_status_and_column_widths(self):
        app = self.app
        table = app.q_tree
        canvas = table.body
        task = gui.ScheduledTask("1", "test", self.threads[0], "msg", time.time()+120, 1, 5)
        task.status = "retrying"
        app.tasks["1"] = task
        app._render_queue()
        table.select("1")
        widths, items = table.widths.copy(), canvas.find_all()
        center = canvas.coords("status")[1]
        with patch.object(gui, "is_thread_locked", side_effect=[True, False]) as check:
            for busy in (True, False):
                app._render_queue()
                self.assertEqual(table.selected, "1")
                self.assertEqual(table.widths, widths)
                self.assertEqual(canvas.find_all(), items)
                self.assertEqual(canvas.itemcget("status", "text"), app.t("retrying"))
                for tag in ("warning", "warning_icon"):
                    self.assertEqual(canvas.itemcget(tag, "state"), "normal" if busy else "hidden")
                if busy:
                    self.assertEqual(canvas.itemcget("warning", "fill"), table.selected_urgent)
                    self.assertEqual(canvas.itemcget("warning_icon", "image"), str(table.icons["warning"]))
                    self.assertLess(canvas.bbox("warning_icon")[2], canvas.bbox("warning")[0])
                    self.assertLess(canvas.coords("status")[1], center)
                else:
                    self.assertEqual(canvas.itemcget("warning", "text"), "")
                    self.assertEqual(canvas.coords("status")[1], center)
            task.status = "done"
            app._render_queue()
            self.assertEqual(check.call_count, 2)

    def test_queue_uses_native_selection_and_keeps_the_last_minute_visible(self):
        app = self.app
        table = app.q_tree
        canvas = table.body
        style = gui.ttk.Style(self.root)
        now = time.time()
        app.tasks["1"] = gui.ScheduledTask("1", "test", self.threads[0], "msg", now+61, 1, 5)
        with patch.object(gui.time, "time", return_value=now) as clock:
            app._render_queue()
            table.select("1")
            self.assertEqual(table.highlight, "#154da6")
            self.assertEqual(table.highlight_text, "white")
            for tag, key in (("row", "background"), ("session", "foreground"), ("time", "foreground"),
                             ("message", "foreground"), ("account", "foreground"), ("status", "foreground")):
                expected = style.lookup("Treeview", key, ("selected", "focus"))
                self.assertEqual(self.root.winfo_rgb(canvas.itemcget(tag, "fill")),
                                 self.root.winfo_rgb(expected))
            self.assertEqual(canvas.itemcget("countdown", "fill"), table.highlight_text)
            clock.return_value += 1
            app._render_queue()
            self.assertEqual(canvas.itemcget("countdown", "fill"), table.selected_urgent)
            table.select(None)
            self.assertEqual(canvas.itemcget("countdown", "fill"), table.urgent)
            self.assertEqual(canvas.itemcget("row", "fill"), table.paper)

    def test_queue_headers_stay_aligned_when_scrollbar_appears_and_disappears(self):
        app = self.app
        table = app.q_tree
        full_width = table.body.winfo_width()
        page = table._page()
        for n in (0, page, page+1, 1, 0):
            app.tasks = {str(i): gui.ScheduledTask(str(i), "test", self.threads[0], "msg",
                                                   time.time()+120, 1, 5) for i in range(n)}
            app._render_queue()
            self.root.update()
            self.assertEqual(bool(table.scroll.winfo_manager()), n > page)
            self.assertEqual(table.header.winfo_width(), table.body.winfo_width())
            self.assertEqual(sum(table.widths), table.body.winfo_width())
            self.assertEqual([h.winfo_width() for h in table.heads], table.widths)
            self.assertTrue(all(h.winfo_height() > 1 for h in table.heads))
            if n <= page:
                self.assertEqual(table.body.winfo_width(), full_width)

    def test_five_and_six_column_settings_place_warnings_in_status(self):
        table = self.app.q_tree
        expected = [0.1, 0.2, 0.4, 0.1, 0.2]
        for shares in (expected, [0.1, 0.2, 0.4, 0.1, 0.05, 0.15]):
            self.app.cfg["queue_column_shares"] = shares
            for lang in ("zh", "en"):
                self.language(lang)
                growth = [w - m for w, m in zip(table.widths, table.minimums)]
                self.assertEqual(len(growth), 5)
                for actual, share in zip(growth, expected):
                    self.assertAlmostEqual(actual, sum(growth) * share, delta=1)
                for h, minimum in zip(table.heads, table.minimums):
                    self.assertLessEqual(h.winfo_reqwidth(), minimum)

    def test_queue_shows_only_local_send_time_under_countdown_at_minimum_width(self):
        app = self.app
        table = app.q_tree
        canvas = table.body

        def values(tag):
            return [text for item in canvas.find_withtag(tag)
                    if (text := canvas.itemcget(item, "text"))]

        now = datetime.datetime(2032, 2, 28, 23, 59, 59).timestamp()
        for tid, delay, status in (("1", 63, "waiting"), ("2", -60, "done")):
            task = gui.ScheduledTask(tid, "test", self.threads[0], "message", now+delay, 1, 5)
            task.status = status
            app.tasks[tid] = task
        with patch.object(gui.time, "time", return_value=now):
            for lang, units in (("zh", ["分", "秒"]), ("en", ["m", "s"])):
                self.language(lang)
                table.widths[2] += table.widths[1] - table.minimums[1]
                table.widths[1] = table.minimums[1]
                table._position_headers()
                self.assertEqual(values("countdown"), ["1", "03", "0"])
                self.assertEqual(values("unit"), [*units, app.t("second")])
                self.assertEqual(values("time"), ["00:01:02", "23:58:59"])
                self.assertFalse(values("relative_day"))
                self.assertEqual(values("account"), ["test", "test"])
                stamp = canvas.bbox("time")
                self.assertGreaterEqual(stamp[0], table.widths[0] + app.p(5))
                self.assertLessEqual(stamp[2], sum(table.widths[:2]) - app.p(5))
                self.assertLess(canvas.coords("countdown")[1], canvas.coords("time")[1])
                self.assertEqual(canvas.coords("time")[0], table.widths[0] + table.widths[1]//2)
        with patch.object(gui.time, "time", return_value=now+1):
            app._render_queue()
            self.assertEqual(values("time")[0], "00:01:02")
            self.assertEqual(values("countdown"), ["1", "02", "0"])

    def test_units_roll_over_without_moving_send_time(self):
        app = self.app
        table = app.q_tree
        canvas = table.body
        target = datetime.datetime(2032, 2, 29, 3, 4, 5).timestamp()
        task = gui.ScheduledTask("1", "test", self.threads[0], "message", target, 1, 5)
        app.tasks["1"] = task
        table.widths[2] += table.widths[1] - table.minimums[1]
        table.widths[1] = table.minimums[1]
        table._position_headers()
        with patch.object(gui.time, "time", return_value=target-3600000):
            app._render_queue()
        stamp = canvas.coords("time")
        items = canvas.find_all()
        for remaining, units, digits in (
                (3599999, "天时分秒", "41155959"), (3909, "时分秒", "10509"),
                (61, "分秒", "101"), (60, "分秒", "100"), (59, "秒", "59"), (1, "秒", "1"),
                (0, "秒", "0"), (-1, "秒", "0")):
            with patch.object(gui.time, "time", return_value=target-remaining):
                app._render_queue()
            self.assertEqual(canvas.find_all(), items)
            self.assertEqual(canvas.coords("time"), stamp)
            self.assertEqual(canvas.itemcget("time", "text"), "03:04:05")
            for tag, expected in (("countdown", digits), ("unit", units)):
                text = "".join(canvas.itemcget(i, "text") for i in canvas.find_withtag(tag))
                self.assertEqual(text, expected)
                for item in canvas.find_withtag(tag):
                    if canvas.itemcget(item, "text"):
                        left, _, right, _ = canvas.bbox(item)
                        self.assertGreaterEqual(left, table.widths[0])
                        self.assertLessEqual(right, sum(table.widths[:2]))
        for status in ("sending", "done", "failed"):
            task.status = status
            app._render_queue()
            self.assertEqual(canvas.itemcget("time", "text"), "03:04:05")
            self.assertEqual(canvas.coords("time"), stamp)
            self.assertEqual(canvas.itemcget("countdown", "text"), "0")
            self.assertEqual(canvas.itemcget("unit", "text"), "秒")

    def test_zero_seconds_persists_until_a_retry_starts(self):
        app = self.app
        canvas = app.q_tree.body
        now = time.time()
        task = gui.ScheduledTask("1", "test", self.threads[0], "message", now, 1, 5)
        app.tasks["1"] = task
        self.language("en")
        for status, delay, elapsed, expected in (
                ("sending", 0, 0, "0"), ("retrying", 5, 1, "4"),
                ("retrying", 5, 5, "0"), ("sending", 5, 6, "0"),
                ("failed", 5, 300, "0")):
            task.status = status
            task.target_ts = now + delay
            with patch.object(gui.time, "time", return_value=now+elapsed):
                app._render_queue()
            self.assertEqual(canvas.itemcget("countdown", "text"), expected)
            self.assertEqual(canvas.itemcget("unit", "text"), "s")
            self.assertEqual(canvas.itemcget("countdown", "fill") == app.q_tree.urgent,
                             expected != "0")

    def test_countdown_digits_change_without_shifting_units(self):
        app = self.app
        canvas = app.q_tree.body
        now = int(time.time())
        task = gui.ScheduledTask("1", "test", self.threads[0], "message", now+600, 1, 5)
        app.tasks["1"] = task
        with patch.object(gui.time, "time", return_value=now):
            app._render_queue()
        positions = [canvas.coords(i) for i in canvas.find_withtag("unit")]
        self.assertEqual(canvas.itemcget("countdown", "text"), "10")
        with patch.object(gui.time, "time", return_value=now+1):
            app._render_queue()
        self.assertEqual(canvas.itemcget("countdown", "text"), "9")
        self.assertEqual([canvas.coords(i) for i in canvas.find_withtag("unit")], positions)

    def test_copy_shortcut_keeps_full_message_and_restores_status(self):
        app = self.app
        text = "First line\n" + "完整消息" * 100
        task = gui.ScheduledTask("7", "test", self.threads[0], text, time.time()+3600, 1, 5)
        app.tasks["7"] = task
        app._render_queue()
        before = app.counts.cget("text")
        app.q_tree.select("7")
        with patch.object(self.root, "clipboard_clear"), patch.object(self.root, "clipboard_append") as copy:
            app.q_tree.body.event_generate("<<Copy>>")
            copy.assert_called_once_with(text)
        self.assertEqual(app.counts.cget("text"), app.t("copied", "7"))
        self.language("en")
        self.assertEqual(app.counts.cget("text"), app.t("copied", "7"))
        with patch.object(gui.time, "monotonic", return_value=time.monotonic()+3):
            self.language("zh")
            self.assertEqual(app.counts.cget("text"), before)
        self.assertEqual(list(app.tasks), ["7"])

    def test_tick_reuses_cells_and_queries_only_visible_sessions(self):
        app = self.app
        table = app.q_tree
        canvas = table.body
        now = time.time()
        for i in range(100):
            thread = self.threads[0 if i < 50 else 1]
            app.tasks[str(i)] = gui.ScheduledTask(str(i), "test", thread, "text", now+150, 1, 5)
        with patch.object(gui.time, "time", return_value=now):
            app._render_queue()
            self.root.update()
        items = canvas.find_all()
        seconds = {item for item in canvas.find_withtag("countdown")
                   if canvas.itemcget(item, "text") == "30"}
        self.assertTrue(seconds)
        self.assertEqual(len(seconds), len(canvas.find_withtag("time")))
        with patch.object(gui, "is_thread_locked", return_value=False) as check, \
             patch.object(canvas, "itemconfigure", wraps=canvas.itemconfigure) as change:
            with patch.object(gui.time, "time", return_value=now+3):
                app._render_queue()
            check.assert_called_once_with("alpha")
            self.assertEqual(canvas.find_all(), items)
            self.assertEqual({call.args[0] for call in change.call_args_list}, seconds)
            self.assertTrue(all(canvas.itemcget(item, "text") == "27" for item in seconds))
            table._move("End", 1)
            self.assertEqual(check.call_args.args, ("beta",))
            self.assertIn("beta", [canvas.itemcget(item, "text") for item in canvas.find_withtag("session")])

    def test_column_drag_persists_resizes_and_resets(self):
        table = self.app.q_tree
        before = table.widths.copy()
        header = table.heads[2]
        x = header.winfo_width() - 2
        header.event_generate("<ButtonPress-1>", x=x, y=6)
        header.event_generate("<B1-Motion>", x=x + 25, y=6)
        header.event_generate("<ButtonRelease-1>", x=x + 25, y=6)
        self.root.update()
        after = table.widths.copy()
        self.assertEqual(after[2], before[2] + 25)
        self.assertEqual(after[3], before[3] - 25)
        self.assertEqual(sum(after), table.body.winfo_width())
        self.app._on_close()
        self.root = gui.tk.Tk()
        self.app = gui.CodexAutoResumeApp(self.root)
        self.root.update()
        table = self.app.q_tree
        self.assertIn("queue_column_shares", self.app.cfg)
        self.assertEqual(table.widths, after)
        self.root.geometry("810x400")
        self.root.update()
        self.assertEqual(sum(table.widths), table.body.winfo_width())
        self.assertTrue(all(w >= minimum for w, minimum in zip(table.widths, table.minimums)))
        header = table.heads[1]
        for _ in range(2):
            header.event_generate("<ButtonPress-1>", x=1, y=6)
            header.event_generate("<ButtonRelease-1>", x=1, y=6)
        self.root.update()
        self.assertNotIn("queue_column_shares", self.app.cfg)

    def test_refresh_cannot_redirect_a_draft_to_another_thread(self):
        app = self.app
        app._new_task()
        self.wait_until(app._selected_thread)
        app.mode_buttons["timer"].invoke()
        self.assertEqual(app._selected_thread()["id"], "alpha")
        app.message.insert("end", " Draft")
        self.threads.pop(0)
        app.refresh_data()
        self.wait_until(lambda: not app.pending_jobs)
        self.assertIsNone(app._selected_thread())
        self.assertTrue(app.add_btn.instate(["disabled"]))
        self.assertTrue(app.message.get("1.0", "end-1c").endswith(" Draft"))
        self.assertFalse(app.tasks)
        app.tree.selection_set("0")
        self.root.update()
        self.assertEqual(app._selected_thread()["id"], "beta")
        self.assertFalse(app.add_btn.instate(["disabled"]))


class DispatchTests(unittest.TestCase):
    def test_bad_quota_events_cannot_hide_a_later_valid_reset(self):
        def row(ts, reset):
            return json.dumps({"timestamp": ts, "rate_limits": {"limit_id": "codex",
                               "primary": {"resets_at": reset}}}).encode()
        records = [row("a", 111), row("b", "oops"), b'{"rate_limits":[],"payload":[1]}',
                   row("d", 10**50), row(None, 1), row("f", 222), row("f", 333)]
        self.assertEqual(gui._quota_events(records, "demo", None)["resets_at"], 333)

    def test_expired_reset_does_not_mask_newer_reset_in_same_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [Path(tmp) / name for name in ("selected", "another", "unrelated")]
            now = int(time.time())
            for i, path in enumerate(paths):
                path.write_text(json.dumps({"timestamp": str(i), "rate_limits": {"limit_id": "codex",
                    "primary": {"resets_at": now + 100*i - 5}}}))
            for only, stamp in [(True, now-5), (False, now+95)]:
                result = gui.detect_next_reset(paths[0], None, only, matched_paths=paths[:2])
                self.assertEqual(result["resets_at"], stamp)

    def test_missing_project_never_falls_back_to_application_directory(self):
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "en"
        with tempfile.TemporaryDirectory() as tmp, patch.object(gui, "find_codex_executable", return_value="codex"), \
             patch.object(gui, "send_desktop_notification") as notify, patch.object(gui, "open_cli") as launch, \
             patch.object(subprocess, "run") as send:
            thread = {"id": "demo", "cwd": str(Path(tmp) / "missing")}
            for interactive in (True, False):
                item = gui.ScheduledTask("1", "a", thread, "hi", 0, 2, 5, open_cli=interactive)
                app._run_task_worker(item)
                self.assertEqual(item.status, "failed")
                self.assertIn("project folder", notify.call_args.args[1])
            launch.assert_not_called()
            send.assert_not_called()

    def test_background_prompt_is_never_interpreted_as_cli_flags(self):
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "en"
        with patch.object(gui, "find_codex_executable", return_value="codex"), \
             patch.object(gui, "send_desktop_notification"), \
             patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            for prompt in ("--help", "-", "--version\n第二行", "继续" * 70000):
                item = gui.ScheduledTask("1", "a", {"id": "demo", "cwd": "."}, prompt, 0, 0, 5)
                app._run_task_worker(item)
                self.assertEqual(run.call_args.args[0], ["codex", "exec", "resume", "demo", "-"])
                self.assertEqual(run.call_args.kwargs["input"], prompt)
