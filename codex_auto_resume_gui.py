#!/usr/bin/env python3
"""Schedule Codex CLI messages with a bilingual Tk desktop interface."""

import base64
import datetime
import glob
import json
import math
import os
import pathlib
import queue
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import tkinter as tk
from functools import lru_cache
from tkinter import font, messagebox, ttk

from i18n import system_language, translate
from task_queue import QueueRow, TaskQueue

if os.name == "nt":
    import msvcrt
else:
    import fcntl

CC_SWITCH_DIR = os.path.expanduser("~/.cc-switch")
CODEX_DIR = os.path.expanduser("~/.codex")
STATE_DB = os.path.join(CODEX_DIR, "state_5.sqlite")
AUTH_JSON = os.path.join(CODEX_DIR, "auth.json")
THREAD_LOCKS_DIR = os.path.join(CODEX_DIR, "thread-writer-locks")
SESSIONS_GLOB = os.path.join(CODEX_DIR, "sessions", "**", "*.jsonl")
RUN_STATE_FILE = os.path.join(CODEX_DIR, "auto_resume_state.json")
CONFIG_FILE = os.path.join(CODEX_DIR, "auto_resume_config.json")
OAUTH_ACCOUNTS_FILE = os.path.join(CC_SWITCH_DIR, "codex_oauth_auth.json")


DEFAULT_CONFIG = {
    "text": None,
    "language": "auto",
    "buffer_seconds": 30,
    "only_selected_session": False,
    "max_retries": 1,
    "retry_delay_seconds": 20,
    "geometry": "920x510",
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
                if "language" not in data and cfg["text"] == "继续":
                    cfg["text"] = None
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    try:
        os.makedirs(CODEX_DIR, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def system_tool_env():
    """Keep PyInstaller's Linux libraries out of system tools such as Node and bash."""
    if not (sys.platform.startswith("linux") and getattr(sys, "frozen", False)):
        return None
    env = os.environ.copy()
    original = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is None:
        env.pop("LD_LIBRARY_PATH", None)
    else:
        env["LD_LIBRARY_PATH"] = original
    return env


def send_desktop_notification(title: str, message: str) -> None:
    """跨平台发送系统桌面通知（无第三方依赖，失败静默忽略）。"""
    try:
        if sys.platform.startswith("linux"):
            notify_send = shutil.which("notify-send")
            if notify_send:
                subprocess.Popen([notify_send, title, message], env=system_tool_env(),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif sys.platform == "darwin":
            script = f'display notification {json.dumps(message, ensure_ascii=False)} with title {json.dumps(title, ensure_ascii=False)}'
            subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif os.name == "nt":
            ps = (
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
                "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
                f"$x = $t.GetElementsByTagName('text'); $x.Item(0).AppendChild($t.CreateTextNode({json.dumps(title, ensure_ascii=False)})) > $null;"
                f"$x.Item(1).AppendChild($t.CreateTextNode({json.dumps(message, ensure_ascii=False)})) > $null;"
                "$toast = [Windows.UI.Notifications.ToastNotification]::new($t);"
                "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Codex Auto Resume').Show($toast);"
            )
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def decode_jwt_payload(token: str) -> dict:
    if not token or "." not in token:
        return {}
    part = token.split(".")[1]
    part += "=" * (-len(part) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(part).decode("utf-8", errors="ignore"))
    except Exception:
        return {}


def fmt_ts(ts: int | float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def get_live_auth_info() -> dict | None:
    if not os.path.exists(AUTH_JSON):
        return None
    try:
        with open(AUTH_JSON, encoding="utf-8") as f:
            data = json.load(f)
        toks = data.get("tokens") or {}
        acct_id = toks.get("account_id")
        idt = decode_jwt_payload(toks.get("id_token", ""))
        oa = idt.get("https://api.openai.com/auth") or {}
        email = idt.get("email") or acct_id or "current-auth"
        plan_type = oa.get("chatgpt_plan_type") or "unknown"
        if not acct_id and not idt:
            return None
        return {
            "key": "codex-auth-json",
            "email": email,
            "chatgpt_account_id": acct_id or oa.get("chatgpt_account_id"),
            "plan_type": plan_type,
            "is_live": True,
            "source": "auth.json",
        }
    except Exception:
        return None


def load_accounts() -> list[dict]:
    live_info = get_live_auth_info()
    live_acct_id = live_info.get("chatgpt_account_id") if live_info else None
    accounts: list[dict] = []
    seen_ids: set[str] = set()

    if os.path.exists(OAUTH_ACCOUNTS_FILE):
        try:
            with open(OAUTH_ACCOUNTS_FILE, encoding="utf-8") as f:
                data = json.load(f)
            for key, info in (data.get("accounts") or {}).items():
                idt = decode_jwt_payload(info.get("id_token", ""))
                oa = idt.get("https://api.openai.com/auth") or {}
                cid = info.get("chatgpt_account_id")
                if cid:
                    seen_ids.add(cid)
                accounts.append(
                    {
                        "key": key,
                        "email": info.get("email", "unknown"),
                        "chatgpt_account_id": cid,
                        "plan_type": oa.get("chatgpt_plan_type") or "unknown",
                        "is_live": bool(cid and cid == live_acct_id),
                        "source": "cc-switch",
                    }
                )
        except Exception:
            pass

    if live_info and (not live_acct_id or live_acct_id not in seen_ids):
        accounts.insert(0, live_info)

    return accounts


def open_sqlite_readonly(db_path: str) -> sqlite3.Connection:
    uri = pathlib.Path(db_path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def load_recent_threads(limit: int = 150) -> list[dict]:
    if not os.path.exists(STATE_DB):
        return []
    try:
        conn = open_sqlite_readonly(STATE_DB)
        cur = conn.cursor()
        rows = cur.execute(
            """
            SELECT id, cwd, title, updated_at, rollout_path, source
            FROM threads
            WHERE archived = 0
              AND source NOT LIKE '%guardian%'
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        conn.close()
    except Exception:
        return []

    threads = []
    for tid, cwd, title, updated_at, rollout_path, source in rows:
        threads.append(
            {
                "id": tid,
                "cwd": cwd or os.getcwd(),
                "title": (title or "").replace("\n", " ").strip()[:90],
                "updated_at": updated_at or 0,
                "rollout_path": rollout_path,
                "source": source,
            }
        )
    return threads


def find_latest_reset_in_file(path: str | None, plan_type: str | None = None):
    if not path:
        return None
    try:
        stat = os.stat(path)
        return _read_reset(path, plan_type, stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


@lru_cache(maxsize=128)
def _read_reset(path, plan_type, mtime_ns, size):
    # Cache only reset metadata, never the session contents.
    latest = None
    try:
        with open(path, "rb") as f:
            for line in f:
                if b'"rate_limits"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except (json.JSONDecodeError, UnicodeError):
                    continue
                rl = (obj.get("payload") or {}).get("rate_limits") or obj.get("rate_limits")
                if not rl or rl.get("limit_id") != "codex" or not rl.get("primary"):
                    continue
                if plan_type and plan_type != "unknown" and rl.get("plan_type") != plan_type:
                    continue
                resets_at = rl["primary"].get("resets_at")
                used = rl["primary"].get("used_percent", 0.0)
                ts = obj.get("timestamp", "")
                if resets_at and (latest is None or ts > latest["recorded_at"]):
                    latest = {
                        "resets_at": int(resets_at),
                        "used_percent": float(used),
                        "plan_type": rl.get("plan_type"),
                        "recorded_at": ts,
                        "source_file": os.path.basename(path),
                    }
    except Exception:
        pass
    return latest


def detect_next_reset(rollout_path: str | None, plan_type: str | None, only_selected_session: bool = False, cancelled=lambda: False):
    info = find_latest_reset_in_file(rollout_path, plan_type)
    if info or only_selected_session:
        return info
    files = []
    for path in glob.iglob(SESSIONS_GLOB, recursive=True):
        if cancelled():
            return None
        try:
            files.append((os.path.getmtime(path), path))
        except OSError:
            continue
    files.sort(reverse=True)
    best = None
    for _, path in files[:50]:
        if cancelled():
            return None
        cand = find_latest_reset_in_file(path, plan_type)
        if cand and (best is None or cand["recorded_at"] > best["recorded_at"]):
            best = cand
    return best


def load_run_state() -> dict:
    if os.path.exists(RUN_STATE_FILE):
        try:
            with open(RUN_STATE_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_run_state(state: dict) -> None:
    os.makedirs(CODEX_DIR, exist_ok=True)
    with open(RUN_STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


def is_thread_locked(thread_id: str) -> bool:
    lock_path = os.path.join(THREAD_LOCKS_DIR, f"{thread_id}.lock")
    if not os.path.exists(lock_path):
        return False
    try:
        with open(lock_path, "r+b") as f:
            if os.name == "nt":
                try:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                    return False
                except OSError:
                    return True
            else:
                try:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                    return False
                except BlockingIOError:
                    return True
    except OSError:
        return False


def run_command_elevated(cmd: list[str], language="en") -> tuple[int, str, str]:
    if os.name == "nt":
        exe = cmd[0]
        args = " ".join(f'"{a}"' for a in cmd[1:])
        ps_cmd = f'Start-Process -FilePath "{exe}" -ArgumentList \'{args}\' -Verb RunAs -Wait'
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return res.returncode, res.stdout or "", res.stderr or ""
    if sys.platform == "darwin":
        import shlex
        shell_cmd = " ".join(shlex.quote(c) for c in cmd)
        osa_script = f'do shell script "{shell_cmd.replace(chr(34), chr(92) + chr(34))}" with administrator privileges'
        res = subprocess.run(
            ["osascript", "-e", osa_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return res.returncode, res.stdout or "", res.stderr or ""
    pkexec = shutil.which("pkexec")
    if pkexec:
        res = subprocess.run(
            [pkexec, *cmd],
            env=system_tool_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return res.returncode, res.stdout or "", res.stderr or ""
    return 127, "", translate(language, "no_pkexec")


def detect_node_install_command() -> tuple[list[str], bool] | None:
    if os.name == "nt":
        winget = shutil.which("winget")
        if winget:
            return ([winget, "install", "-e", "--id", "OpenJS.NodeJS.LTS", "--accept-package-agreements", "--accept-source-agreements"], False)
        return None
    if sys.platform == "darwin":
        brew = shutil.which("brew")
        if brew:
            return ([brew, "install", "node"], False)
        return None
    if shutil.which("pacman"):
        return ([shutil.which("pacman"), "-Syu", "--noconfirm", "nodejs", "npm"], True)
    if shutil.which("apt-get"):
        return ([shutil.which("apt-get"), "install", "-y", "nodejs", "npm"], True)
    if shutil.which("dnf"):
        return ([shutil.which("dnf"), "install", "-y", "nodejs", "npm"], True)
    return None


def find_codex_executable() -> str | None:
    return shutil.which("codex")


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
        self.condition = threading.Condition()
        self.editing = False
        self.stopped = False
        self.state_key = f"{account_email}:{thread['id']}:{int(target_ts)}"

    def start_edit(self):
        # Claim the task under the same lock as the worker's transition to sending.
        with self.condition:
            if self.status == "sending" or self.editing:
                return False
            self.editing = True
            return True

    def finish_edit(self, replace=False):
        with self.condition:
            if replace:
                self.stopped = True
            self.editing = False
            self.condition.notify_all()

    def stop(self, *, pending_only=False):
        with self.condition:
            # A worker may have started sending since the menu was opened.
            if pending_only and (self.status not in ("waiting", "retrying") or self.editing):
                return False
            self.stopped = True
            self.condition.notify_all()
            return True

    def wait_to_send(self):
        with self.condition:
            while not self.stopped:
                remaining = self.target_ts - time.time()
                if self.editing:
                    self.condition.wait()
                elif remaining > 0:
                    self.condition.wait(min(1, remaining))
                else:
                    self.status = "sending"
                    return True
            return False


MUTED = "#555555"
PRIMARY, GREEN, RED = "#123b6a", "#176533", "#ae2215"
FINAL = {"done", "failed"}
STATE_LOCK = threading.Lock()


def duration(seconds):
    hours, remaining = divmod(max(0, math.ceil(seconds)), 3600)
    minutes, seconds = divmod(remaining, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def target_time(mode, now, *, reset=None, delay=0, clock=(0, 0, 0), date=""):
    """Convert the displayed fields to a local timestamp or a translated error key."""
    if mode == "now":
        return now, None
    if mode == "reset":
        if not 0 <= delay <= 600:
            return None, "invalid_buffer"
        if not reset:
            return None, "no_reset"
        if reset <= now:
            return None, "expired"
        return reset + delay, None
    hour, minute, second = clock
    if not (0 <= minute < 60 and 0 <= second < 60 and 0 <= hour <= 999):
        return None, "invalid_timer" if mode == "timer" else "invalid_time"
    if mode == "timer":
        seconds = hour * 3600 + minute * 60 + second
        return (now + seconds, None) if seconds else (None, "invalid_timer")
    try:
        dt = datetime.datetime.strptime(date, "%Y-%m-%d").replace(hour=hour, minute=minute, second=second)
        stamp = int(dt.timestamp())
        if datetime.datetime.fromtimestamp(stamp) != dt:
            raise ValueError
    except (ValueError, OverflowError, OSError):
        return None, "invalid_time"
    return (stamp, None) if stamp > now else (None, "past")


class CodexAutoResumeApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.system_lang = system_language()
        self.preference = self.cfg.get("language", "auto")
        if self.preference not in ("en", "zh", "auto"):
            self.preference = "auto"
        self.lang = self.system_lang if self.preference == "auto" else self.preference
        self.tasks = {}
        self.task_counter = 0
        self.events = queue.SimpleQueue()
        self.pending_jobs = 0
        self.poll_id = None
        self.dialog = self.editing_task = self.source_task = None
        self.accounts, self.all_threads, self.filtered_threads = [], [], []
        self.last_account = self.last_thread = None
        self.cli_state = "waiting_cli"
        self.installing = None
        self.data_version = self.scan_version = 0
        self.scan_pending = self.scan_timer = None
        self.scanning = False
        self.reset_info = None
        self.checking = False
        self.labels = []
        self.language_var = tk.StringVar(value=self.preference)
        self.mode = tk.StringVar(value="reset")
        self.buffer_var = tk.StringVar(value=str(self.cfg["buffer_seconds"]))
        self.only_selected_var = tk.BooleanVar(value=self.cfg["only_selected_session"])
        self.timer = [tk.StringVar(value=v) for v in ("00", "05", "00")]
        later = datetime.datetime.now() + datetime.timedelta(minutes=10)
        self.date = tk.StringVar(value=later.date().isoformat())
        self.clock = [tk.StringVar(value=v) for v in later.strftime("%H %M %S").split()]
        self._style()
        self.root.minsize(self.p(810), self.p(330))
        geometry = self.cfg["geometry"]
        if geometry == DEFAULT_CONFIG["geometry"]:
            geometry = f"{self.p(920)}x{self.p(510)}"
        try:
            root.geometry(geometry)
        except tk.TclError:
            root.geometry(DEFAULT_CONFIG["geometry"])
        self._build_ui()
        self._language_changed()
        self._tick()
        self._background(find_codex_executable, self._cli_checked)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def t(self, key, *args):
        return translate(self.lang, key, *args)

    def _background(self, work, done):
        # Only the main thread touches Tk. Results from closed windows are disposable.
        def worker():
            try:
                result = work()
            except Exception as exc:
                result = exc
            self.events.put((done, (result,)))
        threading.Thread(target=worker, daemon=True).start()
        self.pending_jobs += 1
        if self.poll_id is None:
            self.poll_id = self.root.after(15, self._poll)

    def _poll(self):
        self.poll_id = None
        for _ in range(50):
            try:
                callback, args = self.events.get_nowait()
            except queue.Empty:
                break
            self.pending_jobs -= 1
            try:
                callback(*args)
            except Exception:
                self.root.report_callback_exception(*sys.exc_info())
        # A callback can start another job. Keep at most one timer, and none when idle.
        if self.pending_jobs and self.poll_id is None:
            self.poll_id = self.root.after(65, self._poll)

    def p(self, size):
        return round(size * self.scale)

    def _style(self):
        root = self.root
        self.scale = max(1, min(root.winfo_fpixels("1i") / 96,
                                root.winfo_screenwidth() / 850, root.winfo_screenheight() / 675))
        family = font.nametofont("TkDefaultFont").actual("family")
        if sys.platform == "win32":
            family = "Segoe UI"
        elif sys.platform.startswith("linux") and "Noto Sans CJK SC" in font.families():
            family = "Noto Sans CJK SC"
        self.body = (family, -self.p(14))
        self.small = (family, -self.p(13))
        self.bold = (family, -self.p(14), "bold")
        root.option_add("*Font", self.body)
        style = ttk.Style(root)
        style.configure(".", font=self.body)
        style.configure("TButton", width=0, padding=(self.p(7), self.p(3)))
        style.configure("Action.TButton", font=self.bold)
        style.configure("Treeview", rowheight=self.p(26), font=self.small)
        style.configure("Treeview.Heading", font=self.small)

    def _label(self, parent, key=None, **opts):
        opts.setdefault("font", self.body)
        opts.setdefault("anchor", "w")
        if "fg" in opts:
            opts["foreground"] = opts.pop("fg")
        return ttk.Label(parent, text=self.t(key) if key else "", **opts)

    def _button(self, parent, key, command, style="TButton"):
        widget = ttk.Button(parent, text=self.t(key), command=command, style=style)
        if widget.winfo_toplevel() == self.root:
            self.labels.append((widget, key))
        return widget

    def _build_ui(self):
        p = self.p
        toolbar = ttk.Frame(self.root)
        toolbar.pack(fill="x", padx=p(7), pady=(p(7), p(3)))
        self.new_btn = self._button(toolbar, "new", self._new_task, "Action.TButton")
        self.cancel_btn = self._button(toolbar, "cancel", self.cancel_selected_task)
        for button in (self.new_btn, self.cancel_btn):
            button.pack(side="left", padx=p(2))
        for key in ("en", "zh", "auto"):
            button = ttk.Radiobutton(toolbar, variable=self.language_var, value=key,
                                     command=self._language_changed)
            button.pack(side="right", padx=p(3))
            self.labels.append((button, key))

        bar = ttk.Frame(self.root)
        bar.pack(side="bottom", fill="x", padx=p(7), pady=(0, p(5)))
        self.counts = self._label(bar, font=self.small, relief="sunken", padding=p(3))
        self.counts.pack(side="left", fill="x", expand=True)
        hint = self._label(bar, font=self.small, relief="sunken", padding=p(3))
        hint.pack(side="left", padx=p(3))
        self.labels.append((hint, "shortcut"))
        self.install_btn = self._button(bar, "install", self.install_codex_cli)
        self.cli_label = self._label(bar, font=self.small, relief="sunken", padding=p(3))

        group = ttk.LabelFrame(self.root, padding=p(5))
        self.labels.append((group, "queue"))
        group.pack(fill="both", expand=True, padx=p(8), pady=(0, p(6)))
        inset = ttk.Frame(group, relief="sunken", borderwidth=2, padding=2)
        inset.pack(fill="both", expand=True)
        self.q_tree = TaskQueue(inset, self)
        self.q_tree.pack(fill="both", expand=True)
        self.root.bind("<Control-n>", lambda _: self._new_task())
        if sys.platform == "darwin":
            self.root.bind("<Command-n>", lambda _: self._new_task())
        self.q_tree.body.bind("<Delete>", lambda _: self.cancel_selected_task())
        for var in (self.buffer_var, self.date, *self.timer, *self.clock):
            var.trace_add("write", lambda *_: self._preview())

    def _table(self, parent, columns):
        table = ttk.Treeview(parent, columns=[key for key, _ in columns], height=1,
                             show="headings", selectmode="browse")
        scroll = ttk.Scrollbar(parent, command=table.yview)
        def on_scroll(first, last):
            scroll.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scroll.pack_forget()
            elif not scroll.winfo_manager():
                scroll.pack(side="right", fill="y", before=table)
        table.configure(yscrollcommand=on_scroll)
        for key, width in columns:
            table.column(key, width=self.p(width), minwidth=self.p(36), anchor="w")
            table.heading(key, text=self.t(key), anchor="w")
        table.pack(fill="both", expand=True)
        return table

    def _default_message(self):
        self.message.delete("1.0", "end")
        self.message.insert("1.0", self.t("default"))
        self.message.edit_modified(False)
        self.custom_message = False

    def _language_changed(self):
        self.preference = self.language_var.get()
        self.lang = self.system_lang if self.preference == "auto" else self.preference
        self.root.title(self.t("app"))
        for widget, key in self.labels:
            widget.configure(text=self.t(key))
        self.q_tree.localize(self.t)
        self._render_cli()
        self._render_queue()

    def _show_mode(self):
        if not self.dialog:
            return
        for child in self.fields.winfo_children():
            child.destroy()
        box, mode, p = self.fields, self.mode.get(), self.p
        self.add_btn.configure(text=self.t("confirm_send" if mode == "now" else self.scheduled_action))
        if mode == "now":
            self._label(box, "now_hint", fg=MUTED, font=self.small).pack(side="left", pady=p(5))
        elif mode == "reset":
            self._label(box, "delay").pack(side="left")
            ttk.Spinbox(box, from_=0, to=600, textvariable=self.buffer_var, width=5,
                        justify="center").pack(side="left", padx=p(5))
            self._label(box, "seconds").pack(side="left")
            self._button(box, "detect", self.on_selection_change).pack(side="right")
        else:
            if mode == "custom":
                today = datetime.date.today()
                dates = [(today + datetime.timedelta(days=i)).isoformat() for i in range(31)]
                ttk.Combobox(box, textvariable=self.date, values=dates, width=12).pack(
                    side="left", padx=(0, p(8)))
                for key, day in (("tomorrow", dates[1]), ("today", dates[0])):
                    self._button(box, key, lambda d=day: self.date.set(d)).pack(side="right", padx=p(2))
            else:
                for key, h, m in (("five_hours", 5, 0), ("one_min", 0, 1)):
                    self._button(box, key, lambda h=h, m=m: self._preset(h, m)).pack(side="right", padx=p(2))
            values = self.timer if mode == "timer" else self.clock
            for i, (name, var) in enumerate(zip(("hour", "minute", "second"), values)):
                maximum = (999 if mode == "timer" else 23) if i == 0 else 59
                ttk.Spinbox(box, from_=0, to=maximum, format="%02.0f", wrap=True, textvariable=var,
                            width=4, justify="center", font=self.bold).pack(side="left")
                self._label(box, name).pack(side="left", padx=p(5))
        self.on_selection_change()

    def _preset(self, hours, minutes):
        for var, value in zip(self.timer, (hours, minutes, 0)):
            var.set(f"{value:02d}")

    def _time(self):
        mode = self.mode.get()
        if mode == "now":
            return target_time(mode, time.time())
        if mode == "reset":
            if self.checking:
                return None, "detecting"
            try:
                delay = int(self.buffer_var.get())
            except ValueError:
                return None, "invalid_buffer"
            reset = self.reset_info["resets_at"] if self.reset_info else None
            return target_time(mode, time.time(), reset=reset, delay=delay)
        try:
            clock = [int(v.get()) for v in (self.timer if mode == "timer" else self.clock)]
        except ValueError:
            return None, "invalid_timer" if mode == "timer" else "invalid_time"
        return target_time(mode, time.time(), clock=clock, date=self.date.get())

    def _preview(self):
        if not self.dialog:
            return
        stamp, error = self._time()
        if not self._selected_thread():
            error = "select"
        elif self.source_task and self.last_account and not self._selected_account():
            error = "choose_account"
        color = MUTED if error in ("select", "detecting") else RED
        if error:
            preview = self.t(error)
        elif self.mode.get() == "now":
            preview = self.t("now")
        else:
            preview = self.t("sending_at", fmt_ts(stamp))
        self.dialog_time.configure(text=preview, foreground=color if error else PRIMARY)
        self.add_btn.configure(state="disabled" if error else "normal")

    def _window(self, title, width, height):
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title(title)
        w, h = self.p(width), self.p(height)
        x = max(0, self.root.winfo_rootx() + (self.root.winfo_width()-w)//2)
        y = max(0, self.root.winfo_rooty() + (self.root.winfo_height()-h)//2)
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.minsize(w, h)
        win.transient(self.root)
        win.deiconify()
        win.grab_set()
        return win

    def can_edit_selected(self):
        task = self._selected_task()
        return task is not None and task.status != "sending" and not self.dialog

    def edit_selected_task(self, event=None):
        if self.can_edit_selected():
            self._new_task(self._selected_task())

    def duplicate_selected_task(self, event=None):
        task = self._selected_task()
        if task and not self.dialog:
            self._new_task(task, duplicate=True)

    def copy_selected_message(self):
        task = self._selected_task()
        if task:
            self.root.clipboard_clear()
            self.root.clipboard_append(task.text)

    def _new_task(self, task=None, *, duplicate=False):
        if self.dialog:
            self.dialog.lift()
            return
        if task and not duplicate and not task.start_edit():
            return
        self.source_task = task
        self.editing_task = None if duplicate else task
        self.saved_selection = self.last_account, self.last_thread
        if task:
            self.last_account = task.account_key
            self.last_thread = task.thread["id"]
        self.buffer_var.set(str(task.buffer_seconds if task else self.cfg["buffer_seconds"]))
        self.only_selected_var.set(task.only_selected if task else self.cfg["only_selected_session"])
        self.retries = tk.StringVar(value=task.max_retries if task else self.cfg["max_retries"])
        self.retry_delay = tk.StringVar(value=task.retry_delay if task else self.cfg["retry_delay_seconds"])
        self.mode.set("custom" if task else "reset")
        self._preset(0, 5)
        # Editing a message must not restart its countdown or recompute a quota reset.
        when = datetime.datetime.fromtimestamp(task.target_ts if task else time.time() + 600)
        self.date.set(when.date().isoformat())
        for var, value in zip(self.clock, when.strftime("%H %M %S").split()):
            var.set(value)
        p = self.p
        title = self.t("new_title")
        if task:
            title = self.t("duplicate_title" if duplicate else "edit_title", task.task_id)
        win = self.dialog = self._window(title, 778, 620)
        win.protocol("WM_DELETE_WINDOW", self._close_dialog)
        win.bind("<Escape>", lambda _: self._close_dialog())
        panel = ttk.Frame(win, padding=p(9))
        panel.pack(fill="both", expand=True)

        footer = ttk.Frame(panel)
        footer.pack(side="bottom", fill="x", pady=(p(7), 0))
        self._button(footer, "back", self._close_dialog).pack(side="right")
        self.scheduled_action = "queue_add"
        if self.editing_task:
            self.scheduled_action = "requeue" if task.status in FINAL else "save"
        self.add_btn = self._button(footer, self.scheduled_action, self.add_task_to_queue, "Action.TButton")
        self.add_btn.pack(side="right", padx=p(6))
        self.dialog_time = self._label(footer, font=self.bold)
        self.dialog_time.pack(side="left")

        def section(key, side):
            frame = ttk.LabelFrame(panel, text=self.t(key), padding=p(7))
            frame.pack(side=side, fill="both" if side == "top" else "x", expand=side == "top")
            return frame

        options = section("options", "bottom")
        self.scope_check = ttk.Checkbutton(options, text=self.t("scope"), variable=self.only_selected_var,
                                           command=self.on_selection_change)
        self.scope_check.pack(side="left")
        for key, var, start, end in (("interval", self.retry_delay, 5, 300), ("retries", self.retries, 0, 5)):
            ttk.Spinbox(options, textvariable=var, from_=start, to=end, width=4).pack(side="right")
            self._label(options, key).pack(side="right", padx=(p(12), p(4)))

        message_box = section("write", "bottom")
        self._button(message_box, "reset_prompt", self._default_message).pack(side="right", padx=(p(7), 0))
        self.message = tk.Text(message_box, width=1, height=3, font=self.body, wrap="word", undo=True,
                               padx=p(5), pady=p(3), relief="sunken", borderwidth=2)
        self.message.pack(fill="x", expand=True)
        initial = task.text if task else self.cfg["text"]
        self.custom_message = initial is not None
        self.message.insert("1.0", initial if self.custom_message else self.t("default"))
        self.message.edit_modified(False)

        plan = section("plan", "bottom")
        modes = ttk.Frame(plan)
        modes.pack(fill="x")
        self.mode_buttons = {}
        for key in ("reset", "timer", "custom", "now"):
            button = ttk.Radiobutton(modes, text=self.t(key), variable=self.mode, value=key,
                                     command=self._show_mode)
            button.pack(side="left", padx=(0, p(18)))
            self.mode_buttons[key] = button
        self._label(modes, "local", fg=MUTED, font=self.small).pack(side="right")
        self.fields = ttk.Frame(plan)
        self.fields.pack(fill="x", pady=p(5))
        self.detect_label = self._label(plan, font=self.small)
        self.detect_label.pack(fill="x")

        sessions = section("pick", "top")
        row = ttk.Frame(sessions)
        row.pack(fill="x")
        self._label(row, "account").pack(side="left")
        self.refresh = self._button(row, "refresh", self.refresh_data)
        self.refresh.pack(side="right")
        self.acc_combo = ttk.Combobox(row, state="readonly", width=20)
        self.acc_combo.pack(side="left", fill="x", expand=True, padx=p(8))
        self.acc_combo.bind("<<ComboboxSelected>>", self.on_selection_change)
        row = ttk.Frame(sessions)
        row.pack(fill="x", pady=p(5))
        self.search_var = tk.StringVar()
        self._label(row, "search").pack(side="left")
        self._button(row, "clear_search", lambda: self.search_var.set("")).pack(side="right")
        search = ttk.Entry(row, textvariable=self.search_var)
        search.pack(side="left", fill="x", expand=True, padx=p(8))
        self.search_var.trace_add("write", lambda *_: self._apply_thread_filter())
        self.id_label = self._label(sessions, font=self.small, fg=MUTED, width=1)
        self.id_label.pack(side="bottom", fill="x", pady=(p(3), 0))
        listing = ttk.Frame(sessions)
        listing.pack(fill="both", expand=True)
        self.tree = self._table(listing, (("session", 346), ("folder", 177), ("updated", 168)))
        self.tree.bind("<<TreeviewSelect>>", self._row_changed)
        self.empty_sessions = self._label(listing, anchor="center", fg=MUTED)
        self.selected_id = None
        self.accounts, self.all_threads, self.filtered_threads = [], [], []
        self._show_mode()
        self._render_queue()
        self.refresh_data()
        search.focus_set()

    def _cancel_scan(self):
        self.scan_version += 1
        self.scan_pending = None
        if self.scan_timer is not None:
            self.root.after_cancel(self.scan_timer)
            self.scan_timer = None

    def _close_dialog(self, saved=False):
        if self.dialog:
            task = self.editing_task
            if task:
                if not saved and not task.stopped and task.status not in FINAL and task.target_ts <= time.time():
                    if not messagebox.askyesno(self.t("edit"), self.t("overdue"), parent=self.dialog):
                        return
                task.finish_edit(replace=saved)
                self.editing_task = None
            if not saved or task:
                self.last_account, self.last_thread = self.saved_selection
            self.source_task = None
            self.data_version += 1
            self._cancel_scan()
            self.checking = False
            self.reset_info = self.selected_id = None
            self.dialog.destroy()
            self.dialog = None
            self._render_queue()

    def refresh_data(self):
        self.data_version += 1
        version = self.data_version
        self.refresh.configure(state="disabled")
        self.empty_sessions.configure(text=self.t("loading"))
        self.empty_sessions.place(relx=.5, rely=.5, anchor="center")
        self._preview()

        def loaded(result):
            if not self.dialog or version != self.data_version:
                return
            self.refresh.configure(state="normal")
            if isinstance(result, Exception):
                messagebox.showerror(self.t("warning"), self.t("error", str(result)), parent=self.dialog)
                result = ([], [])
            self.accounts, self.all_threads = result
            task = self.source_task
            if task and not any(th["id"] == task.thread["id"] for th in self.all_threads):
                self.all_threads = [task.thread, *self.all_threads]
            labels = []
            selected = 0
            for i, account in enumerate(self.accounts):
                live = "  ·  " + self.t("live") if account["is_live"] else ""
                labels.append(f"{account['email']}  ·  {account['plan_type']}  ·  {account['source']}{live}")
                if account["is_live"]:
                    selected = i
            self.acc_combo["values"] = labels
            if task and self.last_account and not any(a["key"] == self.last_account for a in self.accounts):
                self.acc_combo.set(self.t("choose_account"))
            elif labels:
                self.acc_combo.current(next((i for i, a in enumerate(self.accounts)
                                             if a["key"] == self.last_account), selected))
            else:
                self.acc_combo.set(self.t("no_account"))
            self._apply_thread_filter()
        self._background(lambda: (load_accounts(), load_recent_threads()), loaded)

    def _apply_thread_filter(self):
        keyword = self.search_var.get().strip().casefold()
        self.filtered_threads = [t for t in self.all_threads if not keyword or any(
            keyword in t[k].casefold() for k in ("id", "title", "cwd"))]
        old = self.tree.get_children()
        if old:
            self.tree.delete(*old)
        selected = "0"
        for i, thread in enumerate(self.filtered_threads):
            if thread["id"] == self.last_thread:
                selected = str(i)
            updated = fmt_ts(thread["updated_at"]) if thread["updated_at"] else "—"
            self.tree.insert("", "end", iid=str(i), values=(
                thread["title"] or thread["id"], os.path.basename(thread["cwd"]) or thread["cwd"], updated))
        if self.filtered_threads:
            self.empty_sessions.place_forget()
            self.tree.selection_set(selected)
            self.tree.focus(selected)
            self.tree.see(selected)
        else:
            self.empty_sessions.configure(text=self.t("no_matches") if keyword else self.t("empty_hint"))
            self.empty_sessions.place(relx=.5, rely=.5, anchor="center")
        self.on_selection_change()

    def _selected_thread(self):
        selection = self.tree.selection()
        return self.filtered_threads[int(selection[0])] if selection else None

    def _selected_account(self):
        index = self.acc_combo.current()
        return self.accounts[index] if 0 <= index < len(self.accounts) else None

    def _row_changed(self, event):
        if self.dialog and event.widget == self.tree:
            thread = self._selected_thread()
            if thread and thread["id"] != self.selected_id:
                self.on_selection_change()

    def on_selection_change(self, event=None):
        self._cancel_scan()
        self.reset_info = None
        self.checking = False
        account, thread = self._selected_account(), self._selected_thread()
        if account:
            self.last_account = account["key"]
        elif not self.source_task:
            self.last_account = None
        if not thread:
            self.selected_id = None
            self.id_label.configure(text="")
            self.detect_label.configure(text="—")
            self._preview()
            return
        self.selected_id = self.last_thread = thread["id"]
        self.id_label.configure(text=f"{thread['id']}   ·   {thread['cwd']}")
        self.checking = self.mode.get() == "reset"
        self._update_detection_label(thread)
        self._preview()
        if self.checking:
            version = self.scan_version
            request = (version, thread, account["plan_type"] if account else None, self.only_selected_var.get())
            self.scan_timer = self.root.after(110, self._start_scan, request)

    def _start_scan(self, request):
        self.scan_timer = None
        version, thread, plan, only = request
        if version != self.scan_version:
            return
        if self.scanning:
            self.scan_pending = request
            return
        self.scanning = True

        def done(info):
            self.scanning = False
            if version == self.scan_version and self.dialog:
                self.checking = False
                if isinstance(info, Exception):
                    messagebox.showerror(self.t("warning"), self.t("error", str(info)), parent=self.dialog)
                else:
                    self.reset_info = info
                self._update_detection_label(thread)
                self._preview()
            if self.scan_pending:
                pending, self.scan_pending = self.scan_pending, None
                self._start_scan(pending)

        self._background(lambda: detect_next_reset(thread["rollout_path"], plan, only,
                                                   lambda: version != self.scan_version), done)

    def _update_detection_label(self, thread):
        busy = is_thread_locked(thread["id"])
        parts = [self.t("busy" if busy else "free")]
        if self.editing_task and self.editing_task.status not in FINAL:
            parts.append(self.t("paused"))
        if self.mode.get() == "timer":
            parts.append(self.t("starts"))
        if self.reset_info:
            info = self.reset_info
            parts += [self.t("reset_at", fmt_ts(info["resets_at"])),
                      self.t("usage", info["used_percent"], info["plan_type"] or "—")]
        self.detect_label.configure(text="   ·   ".join(parts), foreground=RED if busy else GREEN)

    def add_task_to_queue(self):
        thread = self._selected_thread()
        account = self._selected_account()
        old = self.editing_task
        if not thread or (self.source_task and self.last_account and not account):
            return
        try:
            retries, delay = int(self.retries.get()), int(self.retry_delay.get())
            if not (0 <= retries <= 5 and 5 <= delay <= 300):
                raise ValueError
        except ValueError:
            messagebox.showwarning(self.t("options"), self.t("invalid_options"), parent=self.dialog)
            return
        if not self.message.get("1.0", "end-1c").strip():
            messagebox.showwarning(self.t("warning"), self.t("no_text"), parent=self.dialog)
            self.message.focus_set()
            return
        if not find_codex_executable():
            self._cli_checked(None)
            messagebox.showerror(self.t("missing"), self.t("cli_help"), parent=self.dialog)
            return
        if account and not account["is_live"] and not messagebox.askyesno(
                self.t("account_title"), self.t("account_warn", account["email"]), parent=self.dialog):
            return
        if is_thread_locked(thread["id"]) and not messagebox.askyesno(
                self.t("lock_title"), self.t("lock_warn", thread["id"]), parent=self.dialog):
            return
        # Compute the deadline after confirmation, so a countdown never starts early.
        stamp, error = self._time()
        if error:
            self._preview()
            return
        text = self.message.get("1.0", "end-1c").strip()
        email = account["email"] if account else "—"
        if old:
            tid = old.task_id
            if self.mode.get() == "custom" and stamp == int(old.target_ts):
                stamp = old.target_ts
        else:
            self.task_counter += 1
            tid = str(self.task_counter)
        buffer = self.source_task.buffer_seconds if self.source_task else self.cfg["buffer_seconds"]
        try:
            value = int(self.buffer_var.get())
            if 0 <= value <= 600:
                buffer = value
        except ValueError:
            pass
        task = ScheduledTask(tid, email, thread, text, stamp, retries, delay,
                             account_key=account["key"] if account else None,
                             only_selected=self.only_selected_var.get(), buffer_seconds=buffer)
        if not old:
            self.cfg.update(text=text if self.custom_message or self.message.edit_modified() else None,
                            max_retries=retries, retry_delay_seconds=delay,
                            only_selected_session=task.only_selected, buffer_seconds=buffer)
        self.tasks[tid] = task
        self._close_dialog(saved=True)
        self.q_tree.select(tid)
        self.q_tree.body.focus_set()
        threading.Thread(target=self._run_task_worker, args=(task,), daemon=True).start()

    def _selected_task(self):
        return self.tasks.get(self.q_tree.selected)

    def can_cancel_selected(self):
        task = self._selected_task()
        return task is not None and task.status in ("waiting", "retrying") and not self.dialog

    def cancel_selected_task(self):
        task = self._selected_task()
        if task and not self.dialog and task.stop(pending_only=True):
            del self.tasks[task.task_id]
            self._render_queue()

    def can_remove_selected(self):
        task = self._selected_task()
        return task is not None and task.status in FINAL and not self.dialog

    def remove_finished_task(self):
        if self.can_remove_selected():
            del self.tasks[self.q_tree.selected]
            self._render_queue()

    def finished_ids(self):
        return [tid for tid, task in self.tasks.items() if task.status in FINAL]

    def clear_finished_tasks(self, task_ids=None):
        if task_ids is None:
            task_ids = self.finished_ids()
        for tid in task_ids:
            if tid in self.tasks and self.tasks[tid].status in FINAL:
                del self.tasks[tid]
        self._render_queue()

    def _queue_buttons(self):
        self.cancel_btn.configure(state="normal" if self.can_cancel_selected() else "disabled")

    def _render_queue(self):
        now = time.time()
        rows = []
        active_count = 0
        for task in sorted(self.tasks.values(), key=lambda t: (t.status in FINAL, t.target_ts)):
            status = task.status
            active = status not in FINAL
            active_count += int(active)
            waiting = status in ("waiting", "retrying")
            seconds = task.target_ts - now
            busy = active and is_thread_locked(task.thread["id"])
            rows.append(QueueRow(
                task_id=task.task_id,
                countdown=duration(seconds) if waiting else "—",
                session=task.thread["title"] or task.thread["id"],
                message=task.summary,
                scheduled=fmt_ts(task.target_ts),
                account=task.account_email,
                status=self.t("editing" if task.editing and active else status),
                lock=self.t("busy" if busy else "free") if active else "",
                active=active, urgent=waiting and seconds <= 60,
                warning=busy or status == "failed",
            ))
        self.q_tree.update_rows(rows)
        self.counts.configure(text=self.t("counts", active_count, len(rows)-active_count, len(rows)))
        self._queue_buttons()

    def _tick(self):
        if self.tasks:
            self._render_queue()
        if self.dialog:
            self._preview()
            if self._selected_thread():
                self._update_detection_label(self._selected_thread())
        self.tick_id = self.root.after(1000, self._tick)

    def _cli_checked(self, path):
        self.cli_state = "ready" if path and not isinstance(path, Exception) else "missing"
        self._render_cli()

    def _render_cli(self):
        self.install_btn.pack_forget()
        self.cli_label.pack_forget()
        if self.installing:
            self.cli_label.configure(text=self.t("installing", self.installing), foreground=MUTED)
        elif self.cli_state in ("missing", "install_error", "restart"):
            self.install_btn.pack(side="right")
            return
        else:
            self.cli_label.configure(text="●  " + self.t(self.cli_state),
                                     foreground=GREEN if self.cli_state == "ready" else MUTED)
        self.cli_label.pack(side="right")

    def install_codex_cli(self):
        npm = shutil.which("npm")
        if npm:
            self._install("Codex CLI", [npm, "install", "-g", "@openai/codex"], False)
            return
        command = detect_node_install_command()
        if not command:
            messagebox.showerror(self.t("need_npm"), self.t("npm_help"), parent=self.root)
            return
        cmd, admin = command
        prompt = self.t("node_confirm", " ".join(cmd))
        if admin:
            prompt += "\n" + self.t("admin")
        if messagebox.askyesno(self.t("need_npm"), prompt, parent=self.root):
            self._install("Node.js", cmd, admin)

    def _install(self, name, cmd, admin):
        self.installing = name
        self._render_cli()

        def run():
            if admin:
                return run_command_elevated(cmd, self.lang)
            result = subprocess.run(cmd, env=system_tool_env(), capture_output=True,
                                    text=True, encoding="utf-8", errors="replace")
            if name == "Codex CLI" and result.returncode and any(
                    s in result.stderr.lower() for s in ("eacces", "eperm", "permission denied")):
                return run_command_elevated(cmd, self.lang)
            return result.returncode, result.stdout, result.stderr

        def done(result):
            self.installing = None
            if isinstance(result, Exception):
                result = (-1, "", str(result))
            rc, _, err = result
            if rc:
                self.cli_state = "install_error"
                messagebox.showerror(self.t("install_error"), self.t("exit", rc, err[:400]), parent=self.root)
            elif name == "Node.js" and shutil.which("npm"):
                self.install_codex_cli()
                return
            elif name == "Codex CLI" and find_codex_executable():
                self.cli_state = "ready"
                send_desktop_notification(self.t("app"), self.t("installed"))
                messagebox.showinfo(self.t("installed"), find_codex_executable(), parent=self.root)
            else:
                self.cli_state = "restart"
                binary = "npm" if name == "Node.js" else "codex"
                messagebox.showinfo(self.t("restart"), self.t("path_help", binary), parent=self.root)
            self._render_cli()
        self._background(run, done)

    def _run_task_worker(self, task):
        tid = task.task_id
        thread = task.thread
        short_id = thread["id"][:8]

        def finish(status, key, *args):
            task.status = status
            send_desktop_notification(self.t("app") + " · " + self.t(status), self.t(key, *args))

        for attempt in range(1, task.max_retries + 2):
            if not task.wait_to_send():
                return
            codex = find_codex_executable()
            if not codex:
                finish("failed", "cli_lost", tid)
                return
            try:
                result = subprocess.run(
                    [codex, "exec", "resume", thread["id"], task.text],
                    env=system_tool_env(),
                    cwd=thread["cwd"] if os.path.isdir(thread["cwd"]) else None,
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                )
            except OSError:
                result = None
            if result is not None:
                if result.returncode == 0:
                    finish("done", "sent", tid, short_id)
                    # A history write failure must never resend a successful message.
                    try:
                        with STATE_LOCK:
                            state = load_run_state()
                            state[task.state_key] = int(time.time())
                            save_run_state(state)
                    except (OSError, TypeError) as exc:
                        send_desktop_notification(self.t("app"), self.t("state_error", str(exc)))
                    return
                error = result.stderr.strip()
                if "already has an active writer" in error or "thread-store conflict" in error:
                    finish("failed", "conflict", short_id)
                    return
            if attempt <= task.max_retries:
                with task.condition:
                    task.target_ts = time.time() + task.retry_delay
                    task.status = "retrying"
        if not task.stopped:
            finish("failed", "exhausted", tid, task.max_retries + 1)

    def _on_close(self):
        if self.poll_id is not None:
            self.root.after_cancel(self.poll_id)
        self.root.after_cancel(self.tick_id)
        self._cancel_scan()
        self.cfg.update(
            language=self.preference,
            geometry=self.root.geometry(),
        )
        save_config(self.cfg)
        for task in self.tasks.values():
            task.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    CodexAutoResumeApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
