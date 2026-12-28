"""Schedule all waiting messages on one clock, independent of Tk's event loop."""

from bisect import insort
from operator import attrgetter
import threading
import time


class ScheduledTask:
    def __init__(self, task_id: str, account_email: str, thread: dict, text: str, target_ts: int, max_retries: int, retry_delay: int, *,
                 account_key=None, only_selected=False, buffer_seconds=30):
        self.task_id = task_id
        self.account_email = account_email
        self.account_key = account_key
        self.only_selected = only_selected
        self.buffer_seconds = buffer_seconds
        self.thread = thread
        self.text = text
        self.summary = " ".join(text[:256].splitlines())
        self.target_ts = target_ts
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.status = "waiting"
        self.attempts = 0
        self.editing = False
        self.stopped = False
        self.state_key = f"{account_email}:{thread['id']}:{int(target_ts)}"

class TaskScheduler:
    """The same lock protects deadline selection, edits, cancellations and retries."""

    def __init__(self, send, *, clock=time.time):
        self._send = send
        self._clock = clock
        self._changed = threading.Condition()
        self._pending = []
        self._timer = None
        self._closed = False

    def _enqueue(self, task):
        insort(self._pending, task, key=attrgetter("target_ts"))
        if self._timer is None:
            self._timer = threading.Thread(target=self._run, name="queue-timer", daemon=True)
            self._timer.start()
        elif self._pending[0] is task:
            self._changed.notify()

    def submit(self, task):
        with self._changed:
            if not self._closed and not task.stopped and not task.editing and task.status == "waiting":
                if task not in self._pending:
                    self._enqueue(task)

    def retry(self, task):
        with self._changed:
            if self._closed or task.status != "sending":
                return
            task.target_ts = self._clock() + task.retry_delay
            task.status = "retrying"
            self._enqueue(task)

    def _withdraw(self, task):
        if task in self._pending:
            self._pending.remove(task)
            self._changed.notify()

    def start_edit(self, task):
        with self._changed:
            if self._closed or task.status == "sending" or task.editing:
                return False
            self._withdraw(task)
            task.editing = True
            return True

    def finish_edit(self, task, *, replace=False):
        with self._changed:
            if not task.editing:
                return
            task.editing = False
            if replace:
                task.stopped = True
            elif not self._closed and not task.stopped and task.status in ("waiting", "retrying"):
                self._enqueue(task)

    def cancel(self, task):
        with self._changed:
            if task.status not in ("waiting", "retrying") or task.editing:
                return False
            self._withdraw(task)
            task.stopped = True
            return True

    def close(self):
        with self._changed:
            self._closed = True
            for task in self._pending:
                task.stopped = True
            self._pending.clear()
            self._changed.notify()

    def _run(self):
        while True:
            with self._changed:
                if not self._pending:
                    self._timer = None
                    return
                task = self._pending[0]
                remaining = task.target_ts - self._clock()
                if remaining > 0:
                    # Also recheck wall time after sleep/resume and system clock changes.
                    self._changed.wait(min(remaining, 1.0))
                    continue
                self._pending.pop(0)
                task.status = "sending"
                task.attempts += 1
            # A slow CLI call must not hold up another deadline or the UI.
            try:
                threading.Thread(target=self._send, args=(task,), daemon=True).start()
            except RuntimeError:
                task.status = "failed"
