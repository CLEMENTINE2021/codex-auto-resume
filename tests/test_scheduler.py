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
            for error, attempts in (("offline", 3), ("thread-store conflict", 1)):
                run.reset_mock()
                run.return_value = subprocess.CompletedProcess([], 1, "", error)
                t = task("retry", time.time(), retries=2, delay=.03)
                app.scheduler.submit(t)
                self.sent.get(timeout=4)
                self.assertEqual(t.status, "failed")
                self.assertEqual(run.call_count, attempts)
