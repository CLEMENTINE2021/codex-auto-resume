"""Schedule all waiting messages on one clock, independent of Tk's event loop."""

from bisect import insort, insort_left
from operator import attrgetter
import threading
import time


class ScheduledTask:
    def __init__(self, task_id: str, account_email: str, thread: dict, text: str, target_ts: int, max_retries: int, retry_delay: int, *,
                 account_key=None, only_selected=False, buffer_seconds=30, open_cli=False,
                 home=None, identity=None, project=None):
        self.task_id = task_id
        self.account_email = account_email
        self.account_key = account_key
        self.home = home
        self.identity = identity
        self.project = project
        # The same shared session may be opened under two login directories.
        self.session_key = (None if thread.get("shared_history") else home, thread["id"])
        self.waiting_for_session = False
        self.check_after = None
        self.only_selected = only_selected
        self.buffer_seconds = buffer_seconds
        self.open_cli = open_cli
        self.thread = thread
        self.text = text
        self.summary = " ".join(text[:256].splitlines())
        self.target_ts = target_ts
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.status = "waiting"
        self.failure_reason = None
        self.attempts = 0
        self.editing = False
        self.stopped = False


class TaskScheduler:
    """The same lock protects deadline selection, edits, cancellations and retries."""

    def __init__(self, send, *, clock=time.time):
        self._send = send
        self._clock = clock
        self._changed = threading.Condition()
        self._pending = []
        self._running = set()
        self._timer = None
        self._closed = False

    def _enqueue(self, task):
        # Keep a deferred session ahead of a second job with the same deadline.
        insert = insort_left if task.check_after is not None else insort
        insert(self._pending, task, key=attrgetter("target_ts"))
        if self._timer is None:
            self._timer = threading.Thread(target=self._run, name="queue-timer", daemon=True)
            self._timer.start()
        else:
            # A blocked session at the head can make a later row the next deadline.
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
            task.check_after = None
            task.status = "retrying"
            self._enqueue(task)

    def wait_for_session(self, task):
        """Recheck an external lock without spending a send attempt or changing the deadline."""
        with self._changed:
            if self._closed or task.status != "sending":
                return
            task.attempts -= 1
            task.waiting_for_session = True
            task.check_after = self._clock() + 5
            task.status = "waiting"
            self._enqueue(task)

    def _withdraw(self, task):
        task.waiting_for_session = False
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

    def _next_task(self):
        """Skip busy conversations so unrelated deadlines can still fire."""
        now = self._clock()
        busy = set(self._running)
        timeout = None
        for index, task in enumerate(self._pending):
            if task.target_ts > now:
                # Recheck wall time after sleep or clock changes.
                timeout = min(task.target_ts - now, 1.0, timeout or 1.0)
                break
            if task.session_key in busy:
                task.waiting_for_session = True
                continue
            if task.check_after is not None and task.check_after > now:
                busy.add(task.session_key)
                timeout = min(task.check_after - now, 1.0, timeout or 1.0)
                continue
            self._pending.pop(index)
            self._running.add(task.session_key)
            task.waiting_for_session = False
            task.status = "sending"
            task.attempts += 1
            return task
        # A worker release or a change to the queue will wake us.
        self._changed.wait(timeout)

    def _run(self):
        while True:
            with self._changed:
                if not self._pending:
                    self._timer = None
                    return
                task = self._next_task()
                if task is None:
                    continue
            # A slow CLI call must not hold up another deadline or the UI.
            try:
                threading.Thread(target=self._dispatch, args=(task,), daemon=True).start()
            except RuntimeError:
                task.status = "failed"
                self._release(task)

    def _dispatch(self, task):
        try:
            self._send(task)
        except Exception:
            # Never strand the row in "sending" or retry an uncertain delivery.
            if task.status == "sending":
                task.status = "failed"
            raise
        finally:
            self._release(task)

    def _release(self, task):
        with self._changed:
            self._running.discard(task.session_key)
            self._changed.notify()
