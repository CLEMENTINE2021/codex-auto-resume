import queue
import subprocess
import threading
import time
import unittest
from unittest.mock import patch

import codex_auto_resume_gui as gui
from scheduler import ScheduledTask, TaskScheduler


def task(name, when, retries=1, delay=5):
    return ScheduledTask(name, "test", {"id": name, "cwd": "."}, "hello", when, retries, delay)


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.sent = queue.Queue()
        self.scheduler = TaskScheduler(self.sent.put, clock=lambda: self.now)
        self.addCleanup(self.scheduler.close)

    def test_many_deadlines_share_one_timer_and_an_earlier_one_wakes_it(self):
        timer = None
        for i in range(1000):
            self.scheduler.submit(task(str(i), 2000+i))
            timer = timer or self.scheduler._timer
            self.assertIs(self.scheduler._timer, timer)
        first = task("first", self.now)
        self.scheduler.submit(first)
        self.assertIs(self.sent.get(timeout=3), first)
        self.assertFalse(self.scheduler.cancel(first))
        self.assertFalse(self.scheduler.start_edit(first))
        self.assertTrue(self.sent.empty())
        self.scheduler.close()
        timer.join(2)
        self.assertFalse(timer.is_alive())

    def test_edit_blocks_dispatch_and_never_sends_replaced_task(self):
        original = task("1", self.now+50)
        self.scheduler.submit(original)
        self.assertTrue(self.scheduler.start_edit(original))
        self.now += 100
        self.assertFalse(self.scheduler.cancel(original))
        self.scheduler.finish_edit(original, replace=True)
        replacement = task("1", self.now)
        self.scheduler.submit(replacement)
        self.assertIs(self.sent.get(timeout=3), replacement)
        self.assertTrue(original.stopped)
        self.assertTrue(self.sent.empty())

    def test_cancel_edit_restores_overdue_task_once(self):
        original = task("1", self.now+2)
        self.scheduler.submit(original)
        self.assertTrue(self.scheduler.start_edit(original))
        self.now += 100
        self.scheduler.finish_edit(original)
        self.scheduler.finish_edit(original)
        self.assertIs(self.sent.get(timeout=3), original)
        self.assertFalse(self.scheduler.start_edit(original))
        self.assertTrue(self.sent.empty())

    def test_clock_change_and_resume_recheck_wall_time(self):
        t = task("clock", self.now+60)
        self.scheduler.submit(t)
        self.now -= 200
        with self.assertRaises(queue.Empty):
            self.sent.get(timeout=.05)
        self.now = t.target_ts+100
        self.assertIs(self.sent.get(timeout=3), t)

    def test_cancel_retry_and_close_block_rescheduling(self):
        t = task("1", self.now)
        self.scheduler.submit(t)
        self.assertIs(self.sent.get(timeout=3), t)
        self.scheduler.retry(t)
        self.assertEqual(t.status, "retrying")
        self.assertEqual(t.target_ts, self.now+5)
        self.assertTrue(self.scheduler.cancel(t))
        self.now += 10
        other = task("other", self.now)
        self.scheduler.submit(other)
        self.assertIs(self.sent.get(timeout=3), other)
        self.scheduler.close()
        self.scheduler.retry(other)
        self.scheduler.submit(task("never", self.now))
        self.assertEqual(self.scheduler._pending, [])
        self.assertTrue(self.sent.empty())

    def test_slow_send_does_not_block_another_due_task(self):
        gate = threading.Event()
        first_started = threading.Event()
        def send(t):
            if t.task_id == "slow":
                first_started.set()
                gate.wait(5)
            self.sent.put(t)
        scheduler = TaskScheduler(send, clock=lambda: self.now)
        self.addCleanup(scheduler.close)
        self.addCleanup(gate.set)
        slow, fast = task("slow", self.now), task("fast", self.now)
        scheduler.submit(slow)
        self.assertTrue(first_started.wait(3))
        scheduler.submit(fast)
        self.assertIs(self.sent.get(timeout=3), fast)
        gate.set()
        self.assertIs(self.sent.get(timeout=3), slow)

    def test_retry_budget_and_conflicts(self):
        app = object.__new__(gui.CodexAutoResumeApp)
        app.lang = "zh"
        app.scheduler = TaskScheduler(app._run_task_worker)
        self.addCleanup(app.scheduler.close)
        with patch.object(gui, "find_codex_executable", return_value="fake"), \
             patch.object(gui, "send_desktop_notification", side_effect=lambda *a: self.sent.put(a)), \
             patch.object(subprocess, "run") as run:
            for error, attempts in (("offline", 3), ("thread-store conflict", 1),
                                    ("Not inside a trusted directory", 1),
                                    ("ERROR: Your workspace is out of credits.", 1)):
                run.reset_mock()
                run.return_value = subprocess.CompletedProcess([], 1, "", error)
                t = task("retry", time.time(), retries=2, delay=.03)
                app.scheduler.submit(t)
                self.sent.get(timeout=4)
                self.assertEqual(t.status, "failed")
                self.assertEqual(run.call_count, attempts)

    def test_shared_server_wait_preserves_attempt_deadline_and_fifo(self):
        first = task("same", self.now)
        second = task("same", self.now)
        other = task("other", self.now)
        self.scheduler.submit(first)
        self.assertIs(self.sent.get(timeout=3), first)
        # As in a worker, defer before releasing the running session.
        with self.scheduler._changed:
            self.scheduler.submit(second)
            self.scheduler.wait_for_session(first)
        self.scheduler.submit(other)
        self.assertIs(self.sent.get(timeout=3), other)
        self.assertTrue(first.waiting_for_session)
        self.assertEqual((first.status, first.attempts, first.target_ts), ("waiting", 0, self.now))
        self.assertTrue(second.waiting_for_session)
        self.now += 5
        self.scheduler.submit(task("later", self.now + 30))
        self.assertIs(self.sent.get(timeout=3), first)
        self.assertIs(self.sent.get(timeout=3), second)
        self.assertEqual(first.attempts, 1)
        self.scheduler.wait_for_session(second)
        self.assertTrue(self.scheduler.cancel(second))
        self.assertNotIn(second, self.scheduler._pending)

    def test_same_session_waits_while_both_accounts_and_other_sessions_run(self):
        gate = threading.Event()
        def send(item):
            self.sent.put(item.task_id)
            if item.task_id != "next":
                gate.wait(5)

        scheduler = TaskScheduler(send, clock=lambda: self.now)
        self.addCleanup(scheduler.close)
        self.addCleanup(gate.set)
        def submit(label, home, session):
            t = ScheduledTask(label, home, {"id": session}, "hello", self.now, 0, 5, home=home)
            scheduler.submit(t)
            return t

        submit("first", "A", "1")
        self.assertEqual(self.sent.get(timeout=2), "first")
        waiting = submit("next", "A", "1")
        cancelled = submit("cancelled", "A", "1")
        submit("other session", "A", "2")
        submit("other account", "B", "1")
        self.assertEqual({self.sent.get(timeout=2) for _ in range(2)}, {"other session", "other account"})
        self.assertTrue(waiting.waiting_for_session)
        self.assertEqual(waiting.attempts, 0)
        self.assertTrue(scheduler.cancel(cancelled))
        gate.set()
        self.assertEqual(self.sent.get(timeout=2), "next")
        self.assertFalse(waiting.waiting_for_session)
        self.assertEqual(waiting.attempts, 1)

    def test_new_work_wakes_timer_behind_a_blocked_session(self):
        gate = threading.Event()
        first = task("busy", self.now)
        second = task("busy", self.now)

        def send(item):
            self.sent.put(item)
            if item is first:
                gate.wait(5)

        scheduler = TaskScheduler(send, clock=lambda: self.now)
        self.addCleanup(scheduler.close)
        self.addCleanup(gate.set)
        scheduler.submit(first)
        self.assertIs(self.sent.get(timeout=2), first)
        scheduler.submit(second)
        deadline = time.monotonic() + 2
        while not second.waiting_for_session and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertTrue(second.waiting_for_session)
        other = task("other", self.now)
        scheduler.submit(other)
        self.assertIs(self.sent.get(timeout=2), other)
        gate.set()
        self.assertIs(self.sent.get(timeout=2), second)

    def test_worker_exception_releases_session_and_marks_failure(self):
        item = task("broken", self.now)
        item.status = "sending"
        self.scheduler._running.add(item.session_key)
        with patch.object(self.scheduler, "_send", side_effect=ValueError("bad argument")):
            with self.assertRaises(ValueError):
                self.scheduler._dispatch(item)
        self.assertEqual(item.status, "failed")
        self.assertNotIn(item.session_key, self.scheduler._running)
        self.assertFalse(self.scheduler._pending)
