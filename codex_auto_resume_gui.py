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
from collections import deque
from functools import lru_cache
from tkinter import font, messagebox, ttk

from i18n import system_language, translate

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
    "geometry": "940x640",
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


def send_desktop_notification(title: str, message: str) -> None:
    """跨平台发送系统桌面通知（无第三方依赖，失败静默忽略）。"""
    try:
        if sys.platform.startswith("linux"):
            notify_send = shutil.which("notify-send")
            if notify_send:
                subprocess.Popen([notify_send, title, message], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
    def __init__(self, task_id: str, account_email: str, thread: dict, text: str, target_ts: int, max_retries: int, retry_delay: int):
        self.task_id = task_id
        self.account_email = account_email
        self.thread = thread
        self.text = text
        self.target_ts = target_ts
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.status = "waiting"
        self.stop_event = threading.Event()
        self.state_key = f"{account_email}:{thread['id']}:{int(target_ts)}"


BG, CARD, LINE = "#f3f5fa", "#ffffff", "#dfe4ee"
INK, MUTED, PRIMARY = "#18233c", "#586780", "#5046cf"
SOFT, GREEN, RED = "#eeedff", "#08775a", "#ba3648"
FINAL = {"done", "failed", "cancelled"}
STATE_LOCK = threading.Lock()


def duration(seconds):
    hours, remaining = divmod(max(0, math.ceil(seconds)), 3600)
    minutes, seconds = divmod(remaining, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def target_time(mode, now, *, reset=None, delay=0, clock=(0, 0, 0), date=""):
    """Convert the displayed fields to a local timestamp or a translated error key."""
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
        self.history = deque(maxlen=300)
        self.events = queue.SimpleQueue()
        self.dialog = self.log_window = None
        self.accounts, self.all_threads, self.filtered_threads = [], [], []
        self.last_account = self.last_thread = None
        self.cli_state = "waiting_cli"
        self.installing = None
        self.data_version = self.scan_version = 0
        self.scan_pending = None
        self.scanning = False
        self.reset_info = None
        self.checking = False
        self.labels = []
        self.default_prompt = self.cfg["text"] is None
        self.language_var = tk.StringVar(value=self.preference)
        self.mode = tk.StringVar(value="reset")
        self.buffer_var = tk.StringVar(value=str(self.cfg["buffer_seconds"]))
        self.only_selected_var = tk.BooleanVar(value=self.cfg["only_selected_session"])
        self.timer = [tk.StringVar(value=v) for v in ("00", "05", "00")]
        later = datetime.datetime.now() + datetime.timedelta(minutes=10)
        self.date = tk.StringVar(value=later.date().isoformat())
        self.clock = [tk.StringVar(value=v) for v in later.strftime("%H %M %S").split()]
        self._style()
        self.root.configure(bg=BG)
        self.root.minsize(self.p(810), self.p(562))
        geometry = self.cfg["geometry"]
        if geometry == DEFAULT_CONFIG["geometry"]:
            geometry = f"{self.p(940)}x{self.p(640)}"
        try:
            root.geometry(geometry)
        except tk.TclError:
            root.geometry(DEFAULT_CONFIG["geometry"])
        self._build_ui()
        self._language_changed()
        self._tick()
        self._background(find_codex_executable, self._cli_checked)
        self._poll()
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

    def _poll(self):
        for _ in range(50):
            try:
                callback, args = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                callback(*args)
            except Exception:
                self.root.report_callback_exception(*sys.exc_info())
        self.poll_id = self.root.after(65, self._poll)

    def p(self, size):
        return round(size * self.scale)

    def _style(self):
        root = self.root
        self.scale = max(1, min(root.winfo_fpixels("1i") / 96,
                                root.winfo_screenwidth() / 850, root.winfo_screenheight() / 640))
        p = self.p
        family = font.nametofont("TkDefaultFont").actual("family")
        if sys.platform == "win32":
            family = "Segoe UI"
        elif sys.platform.startswith("linux") and "Noto Sans CJK SC" in font.families():
            family = "Noto Sans CJK SC"
        self.body = (family, -p(14))
        self.small = (family, -p(13))
        self.bold = (family, -p(14), "bold")
        self.heading = (family, -p(17), "bold")
        self.title = (family, -p(22), "bold")
        self.number = (family, -p(19), "bold")
        root.option_add("*Font", self.body)
        root.option_add("*TCombobox*Listbox.font", self.body)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background=CARD, foreground=INK, font=self.body)
        for name, color, bg, hover, border in (
            ("TButton", INK, CARD, BG, LINE),
            ("Primary.TButton", CARD, PRIMARY, "#3e35b6", PRIMARY),
            ("Quiet.TButton", PRIMARY, CARD, SOFT, CARD),
            ("Soft.TButton", PRIMARY, SOFT, "#e2e1ff", SOFT),
        ):
            style.configure(name, padding=(p(12), p(6)), width=0, font=self.bold,
                            foreground=color, background=bg, bordercolor=border,
                            lightcolor=bg, darkcolor=bg, relief="flat", focuscolor=border)
            style.map(name, foreground=[("disabled", "#99a4b8")],
                      **{part: [("disabled", BG), ("active", hover)] for part in
                         ("background", "lightcolor", "darkcolor")},
                      bordercolor=[("disabled", LINE), ("active", PRIMARY)])
        style.configure("Primary.TButton", padding=(p(20), p(8)))
        style.configure("Quiet.TButton", padding=(p(8), p(3)))
        style.configure("Soft.TButton", padding=(p(9), p(4)))
        style.configure("Segment.TRadiobutton", background=BG, foreground=MUTED,
                        font=self.small, padding=(p(8), p(6)), anchor="center", focuscolor=BG)
        style.layout("Segment.TRadiobutton", [("Radiobutton.padding", {"sticky": "nswe", "children": [
            ("Radiobutton.focus", {"sticky": "nswe", "children": [
                ("Radiobutton.label", {"sticky": "nswe"})]})]})])
        style.map("Segment.TRadiobutton", background=[("selected", PRIMARY), ("active", "#e1e5f4")],
                  foreground=[("selected", CARD), ("active", PRIMARY)])
        for cls in ("TSpinbox", "TEntry", "TCombobox"):
            style.configure(cls, padding=p(6), arrowsize=p(14), bordercolor=LINE, arrowcolor=MUTED,
                            background=BG, fieldbackground=CARD, lightcolor=CARD, darkcolor=CARD)
            style.map(cls, bordercolor=[("focus", PRIMARY)], fieldbackground=[("readonly", CARD)],
                      foreground=[("readonly", INK)], selectbackground=[("readonly", CARD)],
                      selectforeground=[("readonly", INK)])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Treeview", background=CARD, fieldbackground=CARD, rowheight=p(35),
                        foreground=INK, font=self.small, borderwidth=0)
        style.map("Treeview", background=[("selected", SOFT)], foreground=[("selected", PRIMARY)])
        style.configure("Treeview.Heading", font=self.small, foreground=MUTED, background=BG,
                        relief="flat", padding=(p(4), p(6)), borderwidth=0)
        style.map("Treeview.Heading", background=[("active", BG)])
        style.configure("Vertical.TScrollbar", arrowsize=p(12), borderwidth=0,
                        troughcolor=CARD, background=LINE, lightcolor=LINE, darkcolor=LINE)

    def _label(self, parent, key=None, **kwargs):
        opts = dict(bg=parent["bg"], fg=INK, font=self.body, bd=0, padx=0, pady=0, anchor="w")
        opts.update(kwargs)
        widget = tk.Label(parent, **opts)
        if key:
            widget.configure(text=self.t(key))
            if widget.winfo_toplevel() == self.root:
                self.labels.append((widget, key))
        return widget

    def _button(self, parent, key, command, style="TButton"):
        widget = ttk.Button(parent, text=self.t(key), command=command, style=style)
        if widget.winfo_toplevel() == self.root:
            self.labels.append((widget, key))
        return widget

    def _segments(self, parent, keys, var, command):
        bar = tk.Frame(parent, bg=BG)
        for i, key in enumerate(keys):
            bar.columnconfigure(i, weight=1, uniform="buttons")
            b = ttk.Radiobutton(bar, value=key, text=self.t(key), variable=var,
                                style="Segment.TRadiobutton", command=command)
            b.grid(row=0, column=i, sticky="nsew")
            self.labels.append((b, key))
        return bar

    def _panel(self, parent):
        # Draw the outline once per resize. Widgets inside remain native Tk controls.
        p = self.p
        canvas = tk.Canvas(parent, bg=BG, bd=0, highlightthickness=0, width=1, height=1)
        frame = tk.Frame(canvas, bg=CARD)
        frame.place(x=p(12), y=p(12), relwidth=1, relheight=1, width=-p(24), height=-p(24))

        def resize(event):
            w, h, r = event.width - 1, event.height - 1, p(13)
            canvas.delete("panel")
            canvas.create_polygon(r, 1, w-r, 1, w, 1, w, r, w, h-r, w, h, w-r, h,
                                  r, h, 1, h, 1, h-r, 1, r, 1, 1, r, 1,
                                  smooth=True, fill=CARD, outline=LINE, tags="panel")
        canvas.bind("<Configure>", resize)
        return canvas, frame

    def _icon(self, parent, kind):
        p = self.p
        size = 36 if kind == "brand" else 22
        icon = tk.Canvas(parent, bg=parent["bg"], width=p(size), height=p(size), highlightthickness=0)
        icon.pack(side="left", padx=(0, p(9)))
        if kind == "brand":
            icon.create_oval(0, 0, p(36), p(36), fill=PRIMARY, outline="")
            icon.create_arc(p(8), p(8), p(28), p(28), start=130, extent=278,
                            style="arc", outline=CARD, width=p(2))
            icon.create_polygon(p(23), p(6), p(28), p(13), p(19), p(13), fill=CARD)
            icon.create_line(p(18), p(12), p(18), p(18), p(23), p(21), width=p(2), fill=CARD)
        elif kind == "when_title":
            icon.create_oval(p(2), p(2), p(20), p(20), outline=PRIMARY, width=p(2))
            icon.create_line(p(11), p(5), p(11), p(11), p(15), p(14), width=p(2), fill=PRIMARY)
        elif kind == "prompt":
            icon.create_polygon(*map(p, (2, 3, 20, 3, 20, 16, 10, 16, 5, 20, 5, 16, 2, 16)),
                                fill="", outline=PRIMARY, width=p(2), joinstyle="round")
            for x in (7, 11, 15):
                icon.create_oval(p(x-1), p(9), p(x+1), p(11), fill=PRIMARY, outline="")
        else:
            for y in (5, 11, 17):
                icon.create_line(p(2), p(y), p(5), p(y), fill=PRIMARY, width=p(2))
                icon.create_line(p(8), p(y), p(20), p(y), fill=PRIMARY, width=p(2))

    def _section(self, parent, key):
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x")
        self._icon(row, key)
        self._label(row, key, font=self.heading).pack(side="left")
        return row

    def _build_ui(self):
        p = self.p
        page = tk.Frame(self.root, bg=BG)
        page.pack(fill="both", expand=True, padx=p(22), pady=p(16))
        page.columnconfigure((0, 1), weight=1, uniform="cards")
        page.rowconfigure(1, minsize=p(265))
        page.rowconfigure(2, weight=1)
        head = tk.Frame(page, bg=BG)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, p(16)))
        self._icon(head, "brand")
        self._label(head, "app", font=self.title).pack(side="left")
        langs = self._segments(head, ("auto", "zh", "en"), self.language_var, self._language_changed)
        langs.pack(side="right", padx=(p(16), 0))
        self.install_btn = self._button(head, "install", self.install_codex_cli, "Soft.TButton")
        self.cli_label = self._label(head, font=self.small)
        self.cli_label.pack(side="right")
        left, time_box = self._panel(page)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, p(7)))
        right, prompt = self._panel(page)
        right.grid(row=1, column=1, sticky="nsew", padx=(p(7), 0))
        time_box = self._inner(time_box)
        prompt = self._inner(prompt)
        time_title = self._section(time_box, "when_title")
        self._label(time_title, "local", font=self.small, fg=MUTED).pack(side="right", pady=self.p(5))
        self._segments(time_box, ("reset", "timer", "custom"), self.mode, self._show_mode).pack(
            fill="x", pady=(p(14), p(8)))
        self.preview = self._label(time_box, font=self.small, fg=MUTED, anchor="w")
        self.preview.pack(side="bottom", fill="x", pady=(p(3), p(4)))
        self.fields = tk.Frame(time_box, bg=CARD)
        self.fields.pack(fill="both", expand=True)
        for var in (self.buffer_var, self.date, *self.timer, *self.clock):
            var.trace_add("write", lambda *_: self._preview())
        title = self._section(prompt, "prompt")
        self._button(title, "reset_prompt", self._default_message, "Quiet.TButton").pack(side="right")
        actions = tk.Frame(prompt, bg=CARD)
        actions.pack(side="bottom", fill="x", pady=(p(12), 0))
        self._button(actions, "options", self._settings).pack(side="left")
        self.new_btn = self._button(actions, "new", self._new_task, "Primary.TButton")
        self.new_btn.pack(side="right")
        self.message = tk.Text(prompt, width=1, height=2, bg="#fafbfe", fg=INK, bd=0,
                               highlightthickness=1, highlightcolor=PRIMARY, highlightbackground=LINE,
                               font=(self.body[0], -p(16)), padx=p(12), pady=p(10), wrap="word",
                               undo=True, insertbackground=PRIMARY)
        self.message.pack(fill="both", expand=True, pady=(p(10), 0))
        self.message.insert("1.0", self.cfg["text"] or "")
        self.message.edit_modified(False)
        self.message.bind("<<Modified>>", self._message_changed)
        bottom, queue_box = self._panel(page)
        bottom.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(p(14), 0))
        queue_box = self._inner(queue_box)
        tools = self._section(queue_box, "queue")
        self.next_label = self._label(tools, fg=PRIMARY, font=self.bold)
        self.next_label.pack(side="left", padx=p(14))
        self._button(tools, "log", self._open_log).pack(side="right")
        self.clear_btn = self._button(tools, "clear", self.clear_finished_tasks, "Quiet.TButton")
        self.cancel_btn = self._button(tools, "cancel", self.cancel_selected_task, "Quiet.TButton")
        self.clear_btn.pack(side="right", padx=p(4))
        self.cancel_btn.pack(side="right")
        self.queue_frame = tk.Frame(queue_box, bg=CARD)
        self.queue_frame.pack(fill="both", expand=True, pady=(p(12), 0))
        self.q_columns = (("target", 137), ("countdown", 104), ("session", 176), ("prompt", 147),
                          ("status", 88), ("lock", 89))
        self.queue_listing = tk.Frame(self.queue_frame, bg=CARD)
        self.q_tree = self._table(self.queue_listing, self.q_columns)
        self.table_font = font.Font(font=self.small)
        self._shorten = lru_cache(maxsize=256)(self._fit_text)
        self.q_tree.tag_configure("done", foreground=GREEN)
        self.q_tree.tag_configure("failed", foreground=RED)
        self.q_tree.tag_configure("cancelled", foreground=MUTED)
        self.q_tree.bind("<<TreeviewSelect>>", lambda _: self._queue_buttons())
        self.q_tree.bind("<Double-1>", self._details)
        self.q_tree.bind("<Return>", self._details)
        self.empty = tk.Frame(self.queue_frame, bg=CARD)
        mark = tk.Canvas(self.empty, width=p(54), height=p(54), bg=CARD, highlightthickness=0)
        mark.pack(pady=(0, p(9)))
        mark.create_oval(0, 0, p(54), p(54), fill=SOFT, outline="")
        mark.create_rectangle(p(15), p(16), p(39), p(37), outline=PRIMARY, width=p(2))
        mark.create_line(p(15), p(22), p(39), p(22), fill=PRIMARY, width=p(2))
        for x in (21, 33):
            mark.create_line(p(x), p(12), p(x), p(19), fill=PRIMARY, width=p(2))
        mark.create_line(p(22), p(29), p(26), p(33), p(33), p(26), fill=PRIMARY, width=p(2))
        self._label(self.empty, "no_tasks", font=self.heading, anchor="center").pack()
        self._label(self.empty, "get_started", fg=MUTED, anchor="center").pack(pady=p(6))

    def _inner(self, parent):
        frame = tk.Frame(parent, bg=CARD)
        frame.pack(fill="both", expand=True, padx=self.p(9), pady=self.p(5))
        return frame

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

    def _message_changed(self, event):
        if self.message.edit_modified():
            self.default_prompt = False
            self.message.edit_modified(False)

    def _default_message(self):
        self.default_prompt = True
        self.message.delete("1.0", "end")
        self.message.insert("1.0", self.t("default"))
        self.message.edit_modified(False)

    def _language_changed(self):
        self.preference = self.language_var.get()
        self.lang = self.system_lang if self.preference == "auto" else self.preference
        self.root.title(self.t("app"))
        for widget, key in self.labels:
            widget.configure(text=self.t(key))
        for key, _ in self.q_columns:
            self.q_tree.heading(key, text=self.t(key))
        if self.default_prompt:
            self._default_message()
        self._show_mode()
        self._render_cli()
        self._render_queue()
        if self.log_window:
            self.log_window.title(self.t("log"))
            self._render_log()

    def _show_mode(self):
        for child in self.fields.winfo_children():
            child.destroy()
        p = self.p
        # The field controls are rebuilt on a mode/language change, unlike persistent controls.
        box = tk.Frame(self.fields, bg=CARD)
        box.place(relx=0, rely=.5, anchor="w", relwidth=1)
        mode = self.mode.get()
        if mode == "reset":
            self._label(box, text=self.t("delay"), font=self.body).pack(side="left")
            ttk.Spinbox(box, from_=0, to=600, textvariable=self.buffer_var, width=4,
                        justify="center", font=self.number).pack(side="left", padx=p(10))
            self._label(box, text=self.t("seconds"), fg=MUTED).pack(side="left")
        else:
            row = tk.Frame(box, bg=CARD)
            row.pack(fill="x", pady=(0, p(6)))
            if mode == "timer":
                self._label(row, text=self.t("starts"), font=self.small, fg=MUTED).pack(side="left")
                for key, h, m in (("five_hours", 5, 0), ("one_min", 0, 1)):
                    ttk.Button(row, text=self.t(key), style="Soft.TButton",
                               command=lambda h=h, m=m: self._preset(h, m)).pack(side="right", padx=p(2))
            else:
                dates = [(datetime.date.today() + datetime.timedelta(days=i)).isoformat() for i in range(31)]
                ttk.Combobox(row, textvariable=self.date, values=dates, width=11).pack(side="left")
                for key, day in (("tomorrow", dates[1]), ("today", dates[0])):
                    ttk.Button(row, text=self.t(key), style="Soft.TButton",
                               command=lambda d=day: self.date.set(d)).pack(side="right", padx=p(2))
            clock = tk.Frame(box, bg=CARD)
            clock.pack(fill="x")
            values = self.timer if mode == "timer" else self.clock
            for i, (name, var) in enumerate(zip(("hour", "minute", "second"), values)):
                maximum = (999 if mode == "timer" else 23) if i == 0 else 59
                clock.columnconfigure(i * 2, weight=1, uniform="numbers")
                spin = ttk.Spinbox(clock, from_=0, to=maximum, format="%02.0f", wrap=True,
                                   textvariable=var, width=3, justify="center", font=self.number)
                spin.grid(row=0, column=i*2, sticky="ew")
                self._label(clock, text=self.t(name), fg=MUTED).grid(row=0, column=i*2+1, padx=p(6))
        self._preview()

    def _preset(self, hours, minutes):
        for var, value in zip(self.timer, (hours, minutes, 0)):
            var.set(f"{value:02d}")

    def _time(self):
        mode = self.mode.get()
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
        stamp, error = self._time()
        if self.mode.get() == "reset":
            self.preview.configure(text=self.t("detect_hint"), fg=MUTED, font=self.small)
        else:
            self.preview.configure(text=self.t(error) if error else self.t("sending_at", fmt_ts(stamp)),
                                   fg=RED if error else PRIMARY, font=self.bold)
        if self.dialog:
            if not self._selected_thread():
                error = "select"
            self.dialog_time.configure(text=self.t(error) if error else self.t("sending_at", fmt_ts(stamp)),
                                       fg=(MUTED if error in ("select", "detecting") else RED) if error else PRIMARY)
            self.add_btn.configure(state="disabled" if error else "normal")
            self.now_btn.configure(state="normal" if self._selected_thread() else "disabled")

    def _window(self, title, width, height, modal=True):
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title(title)
        win.configure(bg=CARD)
        w, h = self.p(width), self.p(height)
        x = max(0, self.root.winfo_rootx() + (self.root.winfo_width()-w)//2)
        y = max(0, self.root.winfo_rooty() + (self.root.winfo_height()-h)//2)
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.minsize(w, h)
        win.transient(self.root)
        win.deiconify()
        if modal:
            win.grab_set()
        win.bind("<Escape>", lambda _: win.destroy())
        return win

    def _settings(self):
        win = self._window(self.t("options"), 438, 255)
        box = tk.Frame(win, bg=CARD)
        box.pack(fill="both", expand=True, padx=self.p(22), pady=self.p(20))
        selected = tk.BooleanVar(value=self.only_selected_var.get())
        ttk.Checkbutton(box, text=self.t("scope"), variable=selected).pack(anchor="w", pady=(0, self.p(9)))
        fields = []
        for key, setting, start, end in (("retries", "max_retries", 0, 5),
                                        ("interval", "retry_delay_seconds", 5, 300)):
            row = tk.Frame(box, bg=CARD)
            row.pack(fill="x", pady=self.p(5))
            self._label(row, key).pack(side="left")
            var = tk.StringVar(value=str(self.cfg[setting]))
            ttk.Spinbox(row, textvariable=var, width=5, from_=start, to=end).pack(side="right")
            fields.append(var)

        def save():
            try:
                retries, delay = [int(v.get()) for v in fields]
                if not (0 <= retries <= 5 and 5 <= delay <= 300):
                    raise ValueError
            except ValueError:
                messagebox.showwarning(self.t("options"), self.t("invalid_options"), parent=win)
                return
            self.only_selected_var.set(selected.get())
            self.cfg.update(max_retries=retries, retry_delay_seconds=delay)
            win.destroy()

        actions = tk.Frame(box, bg=CARD)
        actions.pack(side="bottom", fill="x")
        self._button(actions, "save", save, "Primary.TButton").pack(side="right")
        self._button(actions, "back", win.destroy, "Quiet.TButton").pack(side="right", padx=self.p(10))

    def _new_task(self):
        if self.dialog:
            self.dialog.lift()
            return
        if not self.message.get("1.0", "end-1c").strip():
            self.message.focus_set()
            messagebox.showwarning(self.t("warning"), self.t("no_text"), parent=self.root)
            return
        p = self.p
        win = self.dialog = self._window(self.t("new_title"), 760, 544)
        win.protocol("WM_DELETE_WINDOW", self._close_dialog)
        win.bind("<Escape>", lambda _: self._close_dialog())
        panel = tk.Frame(win, bg=CARD)
        panel.pack(fill="both", expand=True, padx=p(20), pady=p(18))
        row = tk.Frame(panel, bg=CARD)
        row.pack(fill="x")
        self._label(row, "account", font=self.bold).pack(side="left")
        self.refresh = self._button(row, "refresh", self.refresh_data)
        self.refresh.pack(side="right")
        self.acc_combo = ttk.Combobox(row, state="readonly", width=20)
        self.acc_combo.pack(side="left", fill="x", expand=True, padx=p(12))
        self.acc_combo.bind("<<ComboboxSelected>>", self.on_selection_change)
        row = tk.Frame(panel, bg=CARD)
        row.pack(fill="x", pady=(p(16), p(9)))
        self._label(row, "sessions", font=self.heading).pack(side="left")
        self.search_var = tk.StringVar()
        self._button(row, "clear_search", lambda: self.search_var.set(""), "Quiet.TButton").pack(side="right")
        search = ttk.Entry(row, textvariable=self.search_var, width=20)
        search.pack(side="right", padx=p(8))
        self._label(row, "search", fg=MUTED, font=self.small).pack(side="right")
        self.search_var.trace_add("write", lambda *_: self._apply_thread_filter())
        footer = tk.Frame(panel, bg=CARD)
        footer.pack(side="bottom", fill="x", pady=(p(12), 0))
        self.add_btn = self._button(footer, "queue_add", self.add_task_to_queue, "Primary.TButton")
        self.add_btn.pack(side="right")
        self.now_btn = self._button(footer, "now", self.send_now)
        self.now_btn.pack(side="right", padx=p(10))
        self._button(footer, "back", self._close_dialog, "Quiet.TButton").pack(side="right")
        self.dialog_time = self._label(footer, font=self.bold)
        self.dialog_time.pack(side="left")
        message = " ".join(self.message.get("1.0", "end-1c").strip().splitlines())
        self._label(panel, text=f"{self.t('prompt')}   ·   {message}", font=self.bold).pack(
            side="bottom", fill="x", pady=(p(9), 0))
        summary = tk.Frame(panel, bg=BG)
        summary.pack(side="bottom", fill="x", pady=(p(8), 0))
        if self.mode.get() == "reset":
            self._button(summary, "detect", self.on_selection_change, "Soft.TButton").pack(
                side="right", padx=p(8))
        self.detect_label = self._label(summary, fg=MUTED, font=self.small)
        self.detect_label.pack(side="left", padx=p(10), pady=p(10))
        self.id_label = self._label(panel, font=self.small, fg=MUTED)
        self.id_label.pack(side="bottom", fill="x", pady=(p(6), 0))
        listing = tk.Frame(panel, bg=CARD)
        listing.pack(fill="both", expand=True)
        self.tree = self._table(listing, (("session", 340), ("folder", 184), ("updated", 159)))
        self.tree.bind("<<TreeviewSelect>>", self._row_changed)
        self.empty_sessions = self._label(listing, anchor="center", fg=MUTED)
        self.selected_id = None
        self.filtered_threads = []
        self.refresh_data()
        search.focus_set()

    def _close_dialog(self):
        if self.dialog:
            self.data_version += 1
            self.scan_version += 1
            self.scan_pending = None
            self.checking = False
            self.reset_info = self.selected_id = None
            self.dialog.destroy()
            self.dialog = None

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
                self.log("error", str(result))
                result = ([], [])
            self.accounts, self.all_threads = result
            labels = []
            selected = 0
            for i, account in enumerate(self.accounts):
                live = "  ·  " + self.t("live") if account["is_live"] else ""
                labels.append(f"{account['email']}  ·  {account['plan_type']}  ·  {account['source']}{live}")
                if account["is_live"]:
                    selected = i
            self.acc_combo["values"] = labels
            if labels:
                self.acc_combo.current(next((i for i, a in enumerate(self.accounts)
                                             if a["key"] == self.last_account), selected))
            else:
                self.acc_combo.set(self.t("no_account"))
            self.log("loaded", len(self.accounts), len(self.all_threads))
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
        self.scan_version += 1
        self.scan_pending = self.reset_info = None
        self.checking = False
        account, thread = self._selected_account(), self._selected_thread()
        self.last_account = account["key"] if account else None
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
            self.root.after(110, lambda: self._start_scan(request))

    def _start_scan(self, request):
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
                    self.log("error", str(info))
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
        if self.reset_info:
            info = self.reset_info
            parts += [self.t("reset_at", fmt_ts(info["resets_at"])),
                      self.t("usage", info["used_percent"], info["plan_type"] or "—")]
        self.detect_label.configure(text="   ·   ".join(parts), fg=RED if busy else GREEN)

    def add_task_to_queue(self):
        self._enqueue(False)

    def send_now(self):
        self._enqueue(True)

    def _enqueue(self, immediate):
        thread = self._selected_thread()
        account = self._selected_account()
        if not thread:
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
        stamp, error = (int(time.time()), None) if immediate else self._time()
        if error:
            self._preview()
            return
        text = self.message.get("1.0", "end-1c").strip()
        email = account["email"] if account else "—"
        self.task_counter += 1
        tid = str(self.task_counter)
        task = ScheduledTask(tid, email, thread, text, stamp,
                             self.cfg["max_retries"], self.cfg["retry_delay_seconds"])
        self.tasks[tid] = task
        self.log("queued", tid, fmt_ts(stamp), email, thread["id"], text)
        self._close_dialog()
        self._render_queue()
        self.q_tree.selection_set(tid)
        self.q_tree.see(tid)
        threading.Thread(target=self._run_task_worker, args=(task,), daemon=True).start()

    def _selected_task(self):
        selected = self.q_tree.selection()
        return self.tasks.get(selected[0]) if selected else None

    def cancel_selected_task(self):
        task = self._selected_task()
        if task and task.status in ("waiting", "retrying"):
            task.stop_event.set()
            task.status = "cancelled"
            self.log("cancelled_log", task.task_id)
            self._render_queue()

    def clear_finished_tasks(self):
        for tid, task in list(self.tasks.items()):
            if task.status in FINAL:
                self.q_tree.delete(tid)
                del self.tasks[tid]
        self._render_queue()

    def _queue_buttons(self):
        task = self._selected_task()
        can_cancel = task and task.status in ("waiting", "retrying")
        self.cancel_btn.configure(state="normal" if can_cancel else "disabled")
        self.clear_btn.configure(state="normal" if any(t.status in FINAL for t in self.tasks.values())
                                 else "disabled")

    def _fit_text(self, text, width):
        limit = width - self.p(12)
        if self.table_font.measure(text) <= limit:
            return text
        left, right = 0, len(text)
        while left < right:
            mid = (left + right + 1) // 2
            if self.table_font.measure(text[:mid] + "…") <= limit:
                left = mid
            else:
                right = mid - 1
        return text[:left] + "…"

    def _render_queue(self):
        now = time.time()
        upcoming = []
        if not self.tasks:
            self.queue_listing.pack_forget()
            self.cancel_btn.pack_forget()
            self.clear_btn.pack_forget()
            self.empty.place(relx=.5, rely=.46, anchor="center")
        else:
            self.empty.place_forget()
            if not self.queue_listing.winfo_manager():
                self.queue_listing.pack(fill="both", expand=True)
                self.clear_btn.pack(side="right", padx=self.p(4))
                self.cancel_btn.pack(side="right")
        for tid, task in self.tasks.items():
            thread = task.thread
            status = task.status
            remaining = "—"
            if status in ("waiting", "retrying"):
                upcoming.append(task.target_ts)
                remaining = duration(task.target_ts - now)
            lock = "—" if status in FINAL else self.t("busy" if is_thread_locked(thread["id"]) else "free")
            title = self._shorten(thread["title"] or thread["id"], self.q_tree.column("session", "width"))
            summary = self._shorten(" ".join(task.text[:160].splitlines()), self.q_tree.column("prompt", "width"))
            values = (fmt_ts(task.target_ts)[5:], remaining, title, summary, self.t(status), lock)
            if not self.q_tree.exists(tid):
                self.q_tree.insert("", "end", iid=tid)
            self.q_tree.item(tid, values=values, tags=(status,))
        self.next_label.configure(text=self.t("next", duration(min(upcoming)-now)) if upcoming else "")
        self._queue_buttons()

    def _tick(self):
        if self.tasks:
            self._render_queue()
        if self.dialog or self.mode.get() != "reset":
            self._preview()
        if self.dialog and self._selected_thread():
            self._update_detection_label(self._selected_thread())
        self.tick_id = self.root.after(1000, self._tick)

    def _details(self, event):
        task = self._selected_task()
        if not task:
            return
        th = task.thread
        title = self.t("details", task.task_id)
        lines = [("status", self.t(task.status)), ("target", fmt_ts(task.target_ts)),
                 ("account", task.account_email), ("session", th["title"]),
                 ("id", th["id"]), ("folder", th["cwd"]), ("prompt", task.text)]
        win = self._window(title, 560, 356)
        box = tk.Text(win, wrap="word", font=self.body, fg=INK, relief="flat",
                      padx=self.p(20), pady=self.p(20), bg=CARD)
        box.pack(fill="both", expand=True)
        box.insert("end", "\n\n".join(f"{self.t(k)}    {v}" for k, v in lines))
        box.configure(state="disabled")

    def log(self, key, *args):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.events.put((self._append_log, ((ts, key, args),)))

    def _append_log(self, record):
        full = len(self.history) == self.history.maxlen
        self.history.append(record)
        if self.log_window:
            self._render_log(None if full else record)

    def _open_log(self):
        if self.log_window:
            self.log_window.lift()
            return
        win = self.log_window = self._window(self.t("log"), 720, 420, modal=False)

        def close():
            self.log_window = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", lambda _: close())
        self.log_box = tk.Text(win, wrap="word", font=self.small, fg=INK, bg=CARD, bd=0,
                               padx=self.p(16), pady=self.p(16), spacing1=self.p(5))
        scroll = ttk.Scrollbar(win, command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_box.pack(fill="both", expand=True)
        self._render_log()

    def _render_log(self, record=None):
        self.log_box.configure(state="normal")
        if record is None:
            self.log_box.delete("1.0", "end")
        for ts, key, args in ([record] if record else self.history):
            self.log_box.insert("end", f"[{ts}]  {self.t(key, *args)}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _cli_checked(self, path):
        self.cli_state = "ready" if path and not isinstance(path, Exception) else "missing"
        self._render_cli()
        if self.cli_state == "ready":
            self.log("raw", f"codex={path}")
        else:
            self.log("missing")

    def _render_cli(self):
        self.install_btn.pack_forget()
        self.cli_label.pack_forget()
        if self.installing:
            self.cli_label.configure(text=self.t("installing", self.installing), fg=MUTED)
        elif self.cli_state in ("missing", "install_error", "restart"):
            self.install_btn.pack(side="right")
            return
        else:
            self.cli_label.configure(text="●  " + self.t(self.cli_state),
                                     fg=GREEN if self.cli_state == "ready" else MUTED)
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
        self.log("start_cmd", " ".join(cmd))

        def run():
            if admin:
                return run_command_elevated(cmd, self.lang)
            result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if name == "Codex CLI" and result.returncode and any(
                    s in result.stderr.lower() for s in ("eacces", "eperm", "permission denied")):
                self.log("admin")
                return run_command_elevated(cmd, self.lang)
            return result.returncode, result.stdout, result.stderr

        def done(result):
            self.installing = None
            if isinstance(result, Exception):
                result = (-1, "", str(result))
            rc, out, err = result
            if out.strip():
                self.log("raw", out.strip()[:400])
            if rc:
                self.cli_state = "install_error"
                self.log("exit", rc, err[:400])
                messagebox.showerror(self.t("install_error"), self.t("exit", rc, err[:400]), parent=self.root)
            elif name == "Node.js" and shutil.which("npm"):
                self.install_codex_cli()
                return
            elif name == "Codex CLI" and find_codex_executable():
                self.cli_state = "ready"
                self.log("installed")
                send_desktop_notification(self.t("app"), self.t("installed"))
                messagebox.showinfo(self.t("installed"), find_codex_executable(), parent=self.root)
            else:
                self.cli_state = "restart"
                binary = "npm" if name == "Node.js" else "codex"
                self.log("path_help", binary)
                messagebox.showinfo(self.t("restart"), self.t("path_help", binary), parent=self.root)
            self._render_cli()
        self._background(run, done)

    def _run_task_worker(self, task):
        tid = task.task_id
        thread = task.thread
        short_id = thread["id"][:8]

        def finish(status, key, *args):
            task.status = status
            self.log(key, *args)
            send_desktop_notification(self.t("app") + " · " + self.t(status), self.t(key, *args))

        for attempt in range(1, task.max_retries + 2):
            while not task.stop_event.is_set():
                remaining = task.target_ts - time.time()
                if remaining <= 0:
                    break
                task.stop_event.wait(min(remaining, 1))
            if task.stop_event.is_set():
                return
            task.status = "sending"
            codex = find_codex_executable()
            if not codex:
                finish("failed", "cli_lost", tid)
                return
            if is_thread_locked(thread["id"]):
                self.log("still_busy", tid, thread["id"])
            self.log("attempt", tid, attempt, thread["id"], task.text)
            try:
                result = subprocess.run(
                    [codex, "exec", "resume", thread["id"], task.text],
                    cwd=thread["cwd"] if os.path.isdir(thread["cwd"]) else None,
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                )
            except OSError as exc:
                self.log("error", str(exc))
            else:
                tail = "\n".join(result.stdout.strip().splitlines()[-4:])
                if tail:
                    self.log("output", tid, tail[:400])
                if result.returncode == 0:
                    finish("done", "sent", tid, short_id)
                    # A history write failure must never resend a successful message.
                    try:
                        with STATE_LOCK:
                            state = load_run_state()
                            state[task.state_key] = int(time.time())
                            save_run_state(state)
                    except (OSError, TypeError) as exc:
                        self.log("state_error", str(exc))
                    return
                error = result.stderr.strip()
                self.log("exit", result.returncode, error[:300])
                if "already has an active writer" in error or "thread-store conflict" in error:
                    finish("failed", "conflict", short_id)
                    return
            if attempt <= task.max_retries:
                task.target_ts = time.time() + task.retry_delay
                task.status = "retrying"
                self.log("retry", tid, task.retry_delay)
        if not task.stop_event.is_set():
            finish("failed", "exhausted", tid, task.max_retries + 1)

    def _on_close(self):
        self.root.after_cancel(self.poll_id)
        self.root.after_cancel(self.tick_id)
        self.scan_version += 1
        self.cfg.update(
            language=self.preference,
            text=None if self.default_prompt else self.message.get("1.0", "end-1c"),
            only_selected_session=self.only_selected_var.get(),
            geometry=self.root.geometry(),
        )
        try:
            delay = int(self.buffer_var.get())
            if 0 <= delay <= 600:
                self.cfg["buffer_seconds"] = delay
        except ValueError:
            pass
        save_config(self.cfg)
        for task in self.tasks.values():
            task.stop_event.set()
        self.root.destroy()


def main():
    root = tk.Tk()
    CodexAutoResumeApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
