#!/usr/bin/env python3
"""Schedule Codex CLI messages with a bilingual Tk desktop interface."""

import datetime
import glob
import json
import math
import os
import pathlib
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from collections import Counter
from functools import lru_cache
from tkinter import filedialog, font, messagebox, ttk

from cc_switch import source_signature, sync_accounts
from cc_switch_dialog import SwitchDialog
from desktop_style import DesktopStyle, GREEN, INK, MUTED, PRIMARY, RED, SELECT, STRIPE
from i18n import system_language, translate
from interactive_cli import account_env, launch_terminal, open_cli
from local_login import ImportProblem, identity, import_current, login_info, preview_import, session_owner
from resume_provider import resume_provider_args
from project_check import ProjectCheck, check_project, project_args
from scheduler import ScheduledTask, TaskScheduler
from send_errors import ERROR_CODES, classify_error, error_text
from session_history import collect_sessions, other_local_sessions, read_threads, still_owned
from session_locks import release_writer
from task_queue import QueueRow, TaskQueue

if os.name == "nt":
    import msvcrt
else:
    import fcntl

CC_SWITCH_DIR = os.path.expanduser("~/.cc-switch")
CODEX_DIR = os.path.realpath(os.path.expanduser(os.environ.get("CODEX_HOME") or "~/.codex"))
STATE_DB = os.path.join(CODEX_DIR, "state_5.sqlite")
AUTH_JSON = os.path.join(CODEX_DIR, "auth.json")
THREAD_LOCKS_DIR = os.path.join(CODEX_DIR, "thread-writer-locks")
SESSIONS_GLOB = os.path.join(CODEX_DIR, "sessions", "**", "*.jsonl")
CONFIG_FILE = os.path.join(CODEX_DIR, "auto_resume_config.json")
OAUTH_ACCOUNTS_FILE = os.path.join(CC_SWITCH_DIR, "codex_oauth_auth.json")


DEFAULT_CONFIG = {
    "text": None,
    "language": "auto",
    "buffer_seconds": 30,
    "only_selected_session": False,
    "open_cli": False,
    "account_homes": [],
    "sync_cc_switch": False,
    "switch_excluded": [],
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


def fmt_ts(ts: int | float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def get_live_auth_info(home=None) -> dict | None:
    path = os.path.join(home, "auth.json") if home else AUTH_JSON
    return login_info(CODEX_DIR, path, home)


def load_accounts() -> list[dict]:
    live_info = get_live_auth_info()
    if live_info:
        return [live_info] if live_info["is_live"] else []
    # Only offer a keychain/API-key login when the CLI confirms it. This
    # runs in the background and is unnecessary for file-based accounts.
    cli = find_codex_executable()
    if cli:
        try:
            result = subprocess.run([cli, "login", "status"], env=system_tool_env(), timeout=3,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
            if result.returncode == 0:
                return [dict(key="default", email="Codex CLI", source="default",
                             plan_type="unknown", is_live=True)]
        except (OSError, subprocess.SubprocessError):
            pass
    return []


def account_catalog(homes):
    # CC Switch's full catalog belongs only in the import dialog.
    accounts = [a for a in load_accounts() if a["is_live"]]
    for home in dict.fromkeys(homes):
        info = get_live_auth_info(home)
        if info and info["is_live"]:
            accounts.append(info)
    return group_accounts(accounts)


def group_accounts(profiles):
    """One picker row per user/workspace, with every session directory attached."""
    groups = {}
    for profile in profiles:
        groups.setdefault(identity(profile), []).append(profile)
    accounts = []
    for members in groups.values():
        # Prefer a separate login, then a longer-lived one. History is
        # resolved independently so switching the default login is safe.
        members.sort(key=lambda a: (bool(a.get("home")), a.get("expires", math.inf)), reverse=True)
        accounts.append(dict(members[0], profiles=members))
    return accounts


def account_profiles(accounts):
    return (profile for account in accounts for profile in account["profiles"])


def account_labels(accounts):
    counts = Counter(a["email"].casefold() for a in accounts)
    labels = []
    for account in accounts:
        name = account["email"]
        if counts[name.casefold()] > 1:
            name += "  ·  " + (account.get("chatgpt_account_id") or "")[-8:]
        if account["plan_type"] != "unknown":
            name += "  ·  " + account["plan_type"]
        labels.append(name if name not in labels else f"{name}  ({len(labels) + 1})")
    return labels


def session_homes(thread, home=None, linked_homes=()):
    if thread.get("shared_history") or (not home and thread.get("owner")):
        return tuple(dict.fromkeys((CODEX_DIR, *linked_homes, home or CODEX_DIR)))
    return (home or CODEX_DIR,)


def task_project(thread, home):
    return check_project(thread["cwd"], home or CODEX_DIR, CODEX_DIR if thread.get("shared_history") else None)


def session_locked(thread, home=None, linked_homes=()):
    return any(is_thread_locked(thread["id"]) if h == CODEX_DIR else is_thread_locked(thread["id"], h)
               for h in session_homes(thread, home, linked_homes))


def load_recent_threads(limit: int = 150, *, home=None, owners=None) -> list[dict]:
    path = os.path.join(home, "state_5.sqlite") if home else STATE_DB
    return read_threads(path, limit, owners)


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
    try:
        with open(path, "rb") as f:
            # Large desktop sessions can exceed hundreds of MB. Look for the
            # latest quota event at the end before scanning the entire log.
            if size > 1024 * 1024:
                f.seek(size - 1024 * 1024)
                f.readline()
                latest = _quota_events(f, path, plan_type)
                if latest:
                    return latest
                f.seek(0)
            return _quota_events(f, path, plan_type)
    except OSError:
        return None


def _quota_events(f, path, plan_type):
    latest = None
    for line in f:
        if b'"rate_limits"' not in line:
            continue
        try:
            obj = json.loads(line)
            rl = (obj.get("payload") or {}).get("rate_limits") or obj.get("rate_limits")
            if not rl or rl.get("limit_id") != "codex" or not rl.get("primary"):
                continue
            if plan_type and plan_type != "unknown" and rl.get("plan_type") != plan_type:
                continue
            resets_at = int(rl["primary"].get("resets_at"))
            ts = obj.get("timestamp", "")
            if not isinstance(ts, str) or resets_at <= 0:
                continue
            if latest is None or ts >= latest["recorded_at"]:
                datetime.datetime.fromtimestamp(resets_at)  # Must be displayable in local time.
                latest = {
                    "resets_at": resets_at,
                    "used_percent": rl["primary"].get("used_percent"),
                    "plan_type": rl.get("plan_type"),
                    "recorded_at": ts,
                    "source_file": os.path.basename(path),
                }
        except (AttributeError, TypeError, ValueError, OverflowError, OSError, RecursionError):
            # A malformed event must not hide subsequent records.
            continue
    return latest


def detect_next_reset(rollout_path: str | None, plan_type: str | None, only_selected_session: bool = False,
                      cancelled=lambda: False, home=None, matched_paths=None):
    if matched_paths is not None:
        # Only paths from this user's indexed sessions may supply quota data.
        if rollout_path is not None and rollout_path not in matched_paths:
            return None
    elif home and rollout_path and not pathlib.Path(rollout_path).resolve().is_relative_to(pathlib.Path(home).resolve()):
        rollout_path = None
    info = find_latest_reset_in_file(rollout_path, plan_type)
    if only_selected_session or (info and info["resets_at"] > time.time()):
        return info
    files = []
    pattern = os.path.join(glob.escape(home), "sessions", "**", "*.jsonl") if home else SESSIONS_GLOB
    for path in matched_paths if matched_paths is not None else glob.iglob(pattern, recursive=True):
        if cancelled():
            return None
        if path == rollout_path:
            continue
        try:
            files.append((os.path.getmtime(path), path))
        except OSError:
            continue
    files.sort(reverse=True)
    best = info
    for _, path in files[:50]:
        if cancelled():
            return None
        cand = find_latest_reset_in_file(path, plan_type)
        if cand and (best is None or cand["recorded_at"] > best["recorded_at"]):
            best = cand
    return best


def is_thread_locked(thread_id: str, home=None) -> bool:
    folder = os.path.join(home, "thread-writer-locks") if home else THREAD_LOCKS_DIR
    lock_path = os.path.join(folder, f"{thread_id}.lock")
    if not os.path.exists(lock_path):
        return False
    try:
        with open(lock_path, "r+b" if os.name == "nt" else "rb") as f:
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
                    # Check for Codex's exclusive writer without locking out
                    # a simultaneous check by the queue or another sender.
                    fcntl.flock(f.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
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


FINAL = {"done", "failed", "in_cli", "account_error", "provider_error"}


def _font_picker(available):
    names = {name.casefold(): name for name in available}

    def first(*choices, fallback):
        return next((names[name.casefold()] for name in choices if name.casefold() in names), fallback)

    return first


def classic_families(available, fallback):
    """Choose installed UI faces, including localized names on Chinese Windows."""
    first = _font_picker(available)
    return {
        "zh": first("SimSun", "宋体", "NSimSun", "新宋体", "WenQuanYi Zen Hei Sharp",
                    "文泉驿点阵正黑", "Songti SC", "STSong", "Noto Serif CJK SC", "Noto Sans CJK SC",
                    fallback=fallback),
        "en": first("Tahoma", "Microsoft Sans Serif", "Arial", "Liberation Sans", "Helvetica", fallback=fallback),
    }


def display_families(available, default, fixed):
    """Use local sans and mono faces for queue text and clocks, respectively."""
    first = _font_picker(available)
    content = first("Noto Sans CJK SC", "Source Han Sans SC", "思源黑体", "Microsoft YaHei UI",
                    "Microsoft YaHei", "微软雅黑", "PingFang SC", "苹方-简", "Segoe UI",
                    "Noto Sans", "Helvetica", "DejaVu Sans", fallback=default)
    numbers = first("JetBrains Mono", "JetBrainsMono Nerd Font Mono", "Cascadia Mono",
                    "Consolas", "Menlo", "DejaVu Sans Mono", fallback=fixed)
    return content, numbers


def remaining_percent(used):
    """Preserve unknown readings instead of reporting a full quota."""
    if isinstance(used, bool):
        return None
    try:
        used = float(used)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(used) or used < 0:
        return None
    return round(max(0.0, 100.0 - used), 1)


def duration(seconds) -> tuple[str, ...]:
    """Omit leading zero units, keeping the smaller units stable as they tick."""
    days, remaining = divmod(max(0, math.ceil(seconds)), 86400)
    hours, remaining = divmod(remaining, 3600)
    minutes, seconds = divmod(remaining, 60)
    parts = (days, hours, minutes, seconds)
    first = next((i for i, value in enumerate(parts) if value), 3)
    return (str(parts[first]), *(f"{value:02d}" for value in parts[first+1:]))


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
        homes = self.cfg.get("account_homes")
        self.cfg["account_homes"] = list(dict.fromkeys(
            h for h in (homes if isinstance(homes, list) else [])
            if isinstance(h, str) and os.path.isabs(h) and h != CODEX_DIR))
        excluded = self.cfg.get("switch_excluded")
        self.cfg["switch_excluded"] = [h for h in (excluded if isinstance(excluded, list) else [])
                                       if isinstance(h, str) and h not in self.cfg["account_homes"]]
        self.cfg["sync_cc_switch"] = self.cfg.get("sync_cc_switch") is True
        self.switch_sync = tk.BooleanVar(value=self.cfg["sync_cc_switch"])
        self.switch_signature = None
        self.switch_sync_running = False
        self.system_lang = system_language()
        self.preference = self.cfg.get("language", "auto")
        if self.preference not in ("en", "zh", "auto"):
            self.preference = "auto"
        self.lang = self.system_lang if self.preference == "auto" else self.preference
        self.tasks = {}
        self.copy_notice = None
        self.scheduler = TaskScheduler(lambda task: self._run_task_worker(task))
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
        default = font.nametofont("TkDefaultFont", root=root).actual("family")
        available = font.families(root)
        self.families = classic_families(available, default)
        fixed = font.nametofont("TkFixedFont", root=root).actual("family")
        self.content_family, self.number_family = display_families(available, default, fixed)
        family = self.families[self.lang]
        # Shared Tk fonts let existing widgets follow a language change in place.
        self.body = font.Font(root=root, family=family, size=-self.p(13))
        self.small = font.Font(root=root, family=family, size=-self.p(12))
        self.emphasis = font.Font(root=root, family=family, size=-self.p(13), weight="bold")
        self.latin = font.Font(root=root, family=self.families["en"], size=-self.p(12))
        root.option_add("*Font", self.body)
        self.local_time = tk.StringVar(value=time.strftime("%H:%M:%S"))
        self.ui = DesktopStyle(self)

    def _label(self, parent, key=None, **opts):
        opts.setdefault("font", self.body)
        opts.setdefault("anchor", "w")
        if "fg" in opts:
            opts["foreground"] = opts.pop("fg")
        return ttk.Label(parent, text=self.t(key) if key else "", **opts)

    def _button(self, parent, key, command, style="TButton"):
        image = self.ui.icons.get(key, "")
        widget = ttk.Button(parent, text=self.t(key), command=command, style=style,
                            image=image, compound="left")
        if widget.winfo_toplevel() == self.root:
            self.labels.append((widget, key))
        return widget

    def _build_ui(self):
        p = self.p
        self.heading = self.ui.heading(self.root, self, self.t("queue"))
        toolbar = ttk.Frame(self.root, style="Toolbar.TFrame", padding=(p(6), p(5)))
        toolbar.pack(fill="x", padx=2, pady=(1, 0))
        self.new_btn = self._button(toolbar, "new", self._new_task, "Action.TButton")
        self.edit_btn = self._button(toolbar, "edit", self.edit_selected_task)
        self.duplicate_btn = self._button(toolbar, "duplicate", self.duplicate_selected_task)
        self.cancel_btn = self._button(toolbar, "cancel", self.cancel_selected_task)
        self.new_btn.pack(side="left", fill="y")
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=p(6))
        for button in (self.edit_btn, self.duplicate_btn, self.cancel_btn):
            button.pack(side="left", fill="y", padx=(0, p(3)))
        for key in ("en", "zh", "auto"):
            button = ttk.Radiobutton(toolbar, variable=self.language_var, value=key,
                                     style="Language.Choice.TRadiobutton", command=self._language_changed)
            button.pack(side="right")
            self.labels.append((button, key))
        ttk.Label(toolbar, image=self.ui.icons["globe"]).pack(side="right", padx=(0, p(3)))

        bar = ttk.Frame(self.root, style="Chrome.TFrame")
        bar.pack(side="bottom", fill="x", padx=p(4), pady=(0, p(4)))
        self.counts = self._label(bar, font=self.small, style="Status.TLabel")
        self.counts.pack(side="left", fill="both", expand=True)
        self.shortcut = self._label(bar, font=self.small, style="Status.TLabel", fg=MUTED)
        self.shortcut.pack(side="left", fill="y", padx=p(3))
        self.install_btn = self._button(bar, "install", self.install_codex_cli, "Small.TButton")
        self.cli_label = self._label(bar, font=self.small, style="Status.TLabel")

        self.q_tree = TaskQueue(self.root, self)
        self.q_tree.pack(fill="both", expand=True, padx=p(4), pady=p(4))
        self.root.bind("<Control-n>", lambda _: self._new_task())
        if sys.platform == "darwin":
            self.root.bind("<Command-n>", lambda _: self._new_task())
        self.q_tree.body.bind("<Delete>", lambda _: self.cancel_selected_task())
        for var in (self.buffer_var, self.date, *self.timer, *self.clock):
            var.trace_add("write", lambda *_: self._preview())

    def _table(self, parent, columns):
        table = ttk.Treeview(parent, columns=[key for key, _ in columns], height=1,
                             show="headings", selectmode="browse")
        for key, width in columns:
            table.column(key, width=self.p(width), minwidth=self.p(36), anchor="w")
            table.heading(key, text=self.t(key), anchor="w")
        self._scrollable(table)
        return table

    @staticmethod
    def _scrollable(table):
        scroll = ttk.Scrollbar(table.master, command=table.yview)

        def on_scroll(first, last):
            scroll.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scroll.pack_forget()
            elif not scroll.winfo_manager():
                scroll.pack(side="right", fill="y", before=table)
        table.configure(yscrollcommand=on_scroll)
        table.pack(fill="both", expand=True)

    def _default_message(self):
        self.message.delete("1.0", "end")
        self.message.insert("1.0", self.t("default"))
        self.message.edit_modified(False)
        self.custom_message = False

    def _language_changed(self):
        self.preference = self.language_var.get()
        self.lang = self.system_lang if self.preference == "auto" else self.preference
        family = self.families[self.lang]
        self.body.configure(family=family)
        self.small.configure(family=family)
        # A larger regular face keeps small Chinese bitmap strokes from merging.
        compact_zh = self.lang == "zh" and self.p(13) <= 16
        self.emphasis.configure(family=family, size=-self.p(14 if compact_zh else 13),
                                weight="normal" if compact_zh else "bold")
        self.root.title(self.t("app"))
        self.heading.itemconfigure("title", text=self.t("queue"))
        self.heading.itemconfigure("local", text=self.t("local"))
        for widget, key in self.labels:
            widget.configure(text=self.t(key))
        self.shortcut.configure(text=self.t("shortcut", "Command" if sys.platform == "darwin" else "Ctrl"))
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
            self._label(box, "now_hint", fg=MUTED, font=self.small).pack(side="left")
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
                ttk.Combobox(box, textvariable=self.date, values=dates, width=10, font=self.latin).pack(
                    side="left", padx=(0, p(8)))
                for key, day in (("tomorrow", dates[1]), ("today", dates[0])):
                    self._button(box, key, lambda d=day: self.date.set(d), "Small.TButton").pack(side="right", padx=p(2))
            else:
                for key, h, m in (("five_hours", 5, 0), ("one_min", 0, 1)):
                    self._button(box, key, lambda h=h, m=m: self._preset(h, m)).pack(side="right", padx=p(2))
            values = self.timer if mode == "timer" else self.clock
            for i, (name, var) in enumerate(zip(("hour", "minute", "second"), values)):
                maximum = (999 if mode == "timer" else 23) if i == 0 else 59
                ttk.Spinbox(box, from_=0, to=maximum, format="%02.0f", wrap=True, textvariable=var,
                            width=3 if maximum == 999 else 2, justify="center", font=self.ui.clock).pack(side="left")
                self._label(box, name, font=self.small).pack(side="left", padx=(p(2), p(5)))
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
        account = self._selected_account()
        if not account:
            error = self._account_hint()
        elif stamp and account.get("expires", math.inf) <= stamp:
            error = "import_too_late"
        elif not self._selected_thread():
            error = "select"
        color = MUTED if error in ("select", "detecting", "loading", "login_needed") else RED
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
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = min(self.p(width), sw), min(self.p(height), sh)
        x = max(0, min(sw-w, self.root.winfo_rootx() + (self.root.winfo_width()-w)//2))
        y = max(0, min(sh-h, self.root.winfo_rooty() + (self.root.winfo_height()-h)//2))
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.minsize(self.p(830), self.p(480))
        win.transient(self.root)
        win.deiconify()
        win.grab_set()
        return win

    def can_edit_selected(self):
        task = self._selected_task()
        return task is not None and task.status != "sending" and not self.dialog

    def show_failure(self, task):
        reason = task.failure_reason
        if not reason:
            return
        text = error_text(reason, self.lang) if reason in ERROR_CODES else self.t(reason, task.task_id)
        messagebox.showerror(f"#{task.task_id} · {self.t(task.status)}", text, parent=self.root)

    def edit_selected_task(self, event=None):
        if self.can_edit_selected():
            self._new_task(self._selected_task())

    def duplicate_selected_task(self, event=None):
        task = self._selected_task()
        if task and not self.dialog:
            self._new_task(task, duplicate=True)

    def copy_selected_message(self, event=None):
        task = self._selected_task()
        if task and not self.dialog:
            self.root.clipboard_clear()
            self.root.clipboard_append(task.text)
            self.copy_notice = (task.task_id, time.monotonic() + 1.5)
            self.counts.configure(text=self.t("copied", task.task_id))
            return "break"

    def _new_task(self, task=None, *, duplicate=False):
        if self.dialog:
            self.dialog.lift()
            return
        if task and not duplicate and not self.scheduler.start_edit(task):
            return
        self.source_task = task
        self.editing_task = None if duplicate else task
        self.saved_selection = self.last_account, self.last_thread
        self.pending_login = None
        if task:
            self.last_account = task.account_key
            self.last_thread = task.thread["id"]
        self.buffer_var.set(str(task.buffer_seconds if task else self.cfg["buffer_seconds"]))
        self.only_selected_var.set(task.only_selected if task else self.cfg["only_selected_session"])
        self.open_cli_var = tk.BooleanVar(value=task.open_cli if task else self.cfg["open_cli"])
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
        win = self.dialog = self._window(title, 920, 540)
        win.protocol("WM_DELETE_WINDOW", self._close_dialog)
        win.bind("<Escape>", lambda _: self._close_dialog())
        self.ui.heading(win, self, title)
        footer = ttk.Frame(win, style="Toolbar.TFrame", padding=(p(9), p(6)))
        footer.pack(side="bottom", fill="x", padx=2, pady=(0, 2))
        self._button(footer, "back", self._close_dialog).pack(side="right", fill="y")
        self.scheduled_action = "queue_add"
        if self.editing_task:
            self.scheduled_action = "requeue" if task.status in FINAL else "save"
        self.add_btn = self._button(footer, self.scheduled_action, self.add_task_to_queue, "Action.TButton")
        self.add_btn.pack(side="right", padx=p(6))
        self.dialog_time = self._label(footer, font=self.emphasis)
        self.dialog_time.pack(side="left", fill="x", expand=True)

        panel = ttk.Frame(win, style="Chrome.TFrame")
        panel.pack(fill="both", expand=True, padx=p(5), pady=p(5))
        panel.columnconfigure(0, weight=42, uniform="pane")
        panel.columnconfigure(1, weight=58, uniform="pane")
        panel.rowconfigure(1, weight=1)
        # Let the session list and message editor absorb changes in window size.
        sessions = ttk.Frame(panel, style="Toolbar.TFrame", padding=p(9))
        sessions.grid(column=0, row=0, rowspan=3, sticky="nsew", padx=(0, p(5)))
        plan = ttk.Frame(panel, style="Toolbar.TFrame", padding=p(9))
        plan.grid(column=1, row=0, sticky="ew")
        message_box = ttk.Frame(panel, style="Toolbar.TFrame", padding=p(9))
        message_box.grid(column=1, row=1, sticky="nsew", pady=p(5))
        options = ttk.Frame(panel, style="Toolbar.TFrame", padding=p(9))
        options.grid(column=1, row=2, sticky="ew")
        search = self._session_picker(sessions)
        self._schedule_fields(plan)
        self._message_editor(message_box, task)
        self._task_options(options)
        self.selected_id = None
        self.accounts, self.all_threads, self.filtered_threads = [], [], []
        self._show_mode()
        self._render_queue()
        self.refresh_data()
        search.focus_set()

    def _section(self, parent, number, key):
        p = self.p
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(0, p(8)))
        ttk.Label(row, text=str(number), anchor="center", foreground="white", background=PRIMARY,
                  font=self.latin, padding=(p(6), p(2))).pack(side="left")
        self._label(row, key, font=self.emphasis, fg=PRIMARY).pack(side="left", padx=p(6))
        return row

    def _session_picker(self, parent):
        p = self.p
        header = self._section(parent, 1, "pick")
        self.refresh = self._button(header, "refresh", self._refresh_accounts, "Small.TButton")
        self.refresh.pack(side="right")
        self.account_btn = self._button(header, "accounts", self._account_menu, "Small.TButton")
        self.account_btn.pack(side="right", padx=p(5))
        self.account_menu = tk.Menu(parent, tearoff=False, font=self.body)
        self.acc_combo = ttk.Combobox(parent, state="readonly", width=1, font=self.small,
                                      exportselection=False, style="Account.TCombobox",
                                      postcommand=self._check_account_files)
        self.acc_combo.pack(fill="x")
        self.acc_combo.bind("<<ComboboxSelected>>", self._account_changed)
        self.local_recents = []
        self.history_bar = ttk.Frame(parent)
        self.history_scope = tk.StringVar(value="mine" if self.cfg.get("history_scope") == "mine" else "local")
        if self.source_task and self.source_task.thread.get("resume_as"):
            self.history_scope.set("local")
        self.history_buttons = {}
        for value, key in (("local", "local_recents"), ("mine", "account_sessions")):
            button = ttk.Radiobutton(self.history_bar, text=self.t(key), style="Language.Choice.TRadiobutton",
                                     variable=self.history_scope, value=value, command=self._history_changed)
            button.pack(side="left", fill="x", expand=True)
            self.history_buttons[value] = button
        row = self.search_row = ttk.Frame(parent)
        row.pack(fill="x", pady=p(7))
        self.search_var = tk.StringVar()
        ttk.Label(row, image=self.ui.icons["search"]).pack(side="left")
        self._button(row, "clear_search", lambda: self.search_var.set(""), "Small.TButton").pack(
            side="right", padx=(p(5), 0))
        search = ttk.Entry(row, textvariable=self.search_var, width=1)
        search.pack(fill="x", expand=True)
        hint = self._label(search, "search", font=self.small, fg=MUTED, background="white", cursor="xterm")
        hint.bind("<Button-1>", lambda _: search.focus_set())

        def filter_sessions(*_):
            if self.search_var.get():
                hint.place_forget()
            else:
                hint.place(x=p(8), rely=.5, anchor="w")
            self._apply_thread_filter()

        hint.place(x=p(8), rely=.5, anchor="w")
        self.search_var.trace_add("write", filter_sessions)
        self.id_label = self._label(parent, font=self.small, fg=MUTED, width=1, justify="left")
        self.id_label.pack(side="bottom", fill="x", pady=(p(7), 0))
        listing = ttk.Frame(parent, style="Inset.TFrame", padding=2)
        listing.pack(fill="both", expand=True)
        self.tree = self._table(listing, (("session", 157), ("folder", 68), ("updated", 95)))
        self.tree.tag_configure("alternate", background=STRIPE)
        self.tree.bind("<<TreeviewSelect>>", self._row_changed)
        self.empty_sessions = self._label(listing, anchor="center", fg=MUTED, background="white")
        return search

    def _history_changed(self):
        self.cfg["history_scope"] = self.history_scope.get()
        self._account_changed()

    def _schedule_fields(self, parent):
        p = self.p
        header = self._section(parent, 2, "plan")
        self.quota_label = self._label(header, font=self.small, fg=PRIMARY)
        self.quota_label.pack(side="right")
        modes = ttk.Frame(parent)
        modes.pack(fill="x")
        self.mode_buttons = {}
        for col, key in enumerate(("reset", "timer", "custom", "now")):
            modes.columnconfigure(col, weight=1, uniform="time")
            button = ttk.Radiobutton(modes, text=self.t(key), variable=self.mode, value=key,
                                     command=self._show_mode, style="Choice.TRadiobutton")
            button.grid(row=0, column=col, sticky="ew")
            self.mode_buttons[key] = button
        self.fields = ttk.Frame(parent, height=p(34))
        self.fields.pack_propagate(False)
        self.fields.pack(fill="x", pady=(p(7), p(4)))
        self.detect_label = self._label(parent, font=self.small, width=1)
        self.detect_label.pack(fill="x")

    def _message_editor(self, parent, task):
        p = self.p
        header = self._section(parent, 3, "write")
        self._button(header, "reset_prompt", self._default_message, "Small.TButton").pack(side="right")
        self.open_cli_check = ttk.Checkbutton(header, text=self.t("open_cli"), variable=self.open_cli_var,
                                              command=self._show_send_options)
        self.open_cli_check.pack(side="right", padx=p(8))
        frame = ttk.Frame(parent, style="Inset.TFrame", padding=2)
        frame.pack(fill="both", expand=True)
        self.message = tk.Text(frame, width=1, height=2, font=self.body, wrap="word", undo=True,
                               padx=p(7), pady=p(5), spacing3=p(2), highlightthickness=0, bd=0,
                               background="white", foreground=INK, insertbackground=INK,
                               selectbackground=SELECT, selectforeground="white")
        self._scrollable(self.message)
        initial = task.text if task else self.cfg["text"]
        self.custom_message = initial is not None
        self.message.insert("1.0", initial if self.custom_message else self.t("default"))
        self.message.edit_modified(False)

    def _task_options(self, parent):
        p = self.p
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(0, p(6)))
        self._label(row, "options", fg=PRIMARY, font=self.emphasis).pack(side="left")
        self.scope_check = ttk.Checkbutton(row, text=self.t("scope"), variable=self.only_selected_var,
                                           command=self.on_selection_change)
        self.scope_check.pack(side="right")
        details = ttk.Frame(parent)
        details.pack(fill="x")
        self.retry_fields = ttk.Frame(details)
        self.cli_hint = self._label(details, "cli_hint", font=self.small, fg=PRIMARY)
        self.retry_fields.grid(row=0, column=0, sticky="w")
        self.cli_hint.grid(row=0, column=0, sticky="w")
        for key, var, start, end in (("retries", self.retries, 0, 5), ("interval", self.retry_delay, 5, 300)):
            self._label(self.retry_fields, key).pack(side="left", padx=(0, p(5)))
            entry = ttk.Spinbox(self.retry_fields, textvariable=var, from_=start, to=end, width=4, justify="center")
            entry.pack(side="left", padx=(0, p(20)))
        details.rowconfigure(0, minsize=entry.winfo_reqheight())
        self._show_send_options()

    def _show_send_options(self):
        if self.open_cli_var.get():
            self.retry_fields.grid_remove()
            self.cli_hint.grid()
        else:
            self.cli_hint.grid_remove()
            self.retry_fields.grid()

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
                self.scheduler.finish_edit(task, replace=saved)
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

    def _account_menu(self):
        menu = self.account_menu
        menu.delete(0, "end")
        account = self._selected_group() or {}
        home = account.get("home")
        menu.add_command(label=self.t("import_local"), command=self._import_local)
        menu.add_command(label=self.t("import_switch"), command=self._import_switch)
        menu.add_checkbutton(label=self.t("switch_auto"), variable=self.switch_sync,
                             command=self._toggle_switch_sync)
        menu.add_command(label=self.t("new_account"), command=self._login_account)
        menu.add_command(label=self.t("link_home"), command=self._link_home)
        menu.add_separator()
        menu.add_command(label=self.t("new_session"), command=self._new_session,
                         state="normal" if account else "disabled")
        if home:
            menu.add_command(label=self.t("unlink_home"), command=lambda: self._unlink_home(home))
        btn = self.account_btn
        menu.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())

    def _import_switch(self):
        return SwitchDialog(self, CODEX_DIR, OAUTH_ACCOUNTS_FILE, AUTH_JSON)

    def _toggle_switch_sync(self):
        self.cfg["sync_cc_switch"] = self.switch_sync.get()
        self.switch_signature = None
        save_config(self.cfg)
        self._watch_switch()

    def _refresh_accounts(self):
        if self.cfg["sync_cc_switch"]:
            # Also check provider records that only changed in the database.
            self.switch_signature = None
            self._watch_switch()
        else:
            self.refresh_data()

    def _watch_switch(self):
        if not self.cfg["sync_cc_switch"] or self.switch_sync_running:
            return
        stamp = source_signature(OAUTH_ACCOUNTS_FILE, AUTH_JSON)
        if stamp == self.switch_signature:
            return
        self.switch_sync_running = True
        excluded = tuple(self.cfg["switch_excluded"])

        def synced(homes):
            self.switch_sync_running = False
            if not self.cfg["sync_cc_switch"]:
                return
            self.switch_signature = stamp
            if not isinstance(homes, Exception):
                self._link_imports(homes, automatic=True)
            if self.dialog:
                # Keep the selected sender, session and draft on a global switch.
                self.refresh_data()
                for child in self.dialog.winfo_children():
                    if isinstance(child, SwitchDialog):
                        child.refresh()

        self._background(lambda: sync_accounts(CODEX_DIR, OAUTH_ACCOUNTS_FILE, AUTH_JSON,
                                               excluded=excluded), synced)

    def _import_local(self):
        title = self.t("import_local_title")
        try:
            info = preview_import(AUTH_JSON)
            prompt = self.t("import_confirm", info["email"], fmt_ts(info["expires"]))
            if not messagebox.askyesno(title, prompt, parent=self.dialog):
                return
            home = import_current(CODEX_DIR, AUTH_JSON, info)
        except ImportProblem as exc:
            messagebox.showwarning(title, self.t(str(exc)), parent=self.dialog)
            return
        self._select_home(home)

    def _select_home(self, home):
        self._select_homes([home])

    def _link_imports(self, homes, *, automatic=False):
        linked = self.cfg["account_homes"]
        excluded = self.cfg["switch_excluded"]
        added = [home for home in dict.fromkeys(homes)
                 if home not in linked and not (automatic and home in excluded)]
        if added:
            self.cfg["switch_excluded"] = [home for home in excluded if home not in added]
            linked.extend(added)
            save_config(self.cfg)

    def _select_homes(self, homes):
        self._link_imports(homes)
        self.search_var.set("")
        self.last_account = "home:" + homes[0]
        self.last_thread = None
        self.refresh_data()

    def _link_home(self):
        folder = filedialog.askdirectory(parent=self.dialog, title=self.t("link_title"), mustexist=True)
        if not folder:
            return
        home = os.path.realpath(folder)
        info = get_live_auth_info(home)
        if os.path.normcase(home) == os.path.normcase(CODEX_DIR) or not info or not info["is_live"]:
            messagebox.showwarning(self.t("account_title"), self.t("invalid_home"), parent=self.dialog)
            return
        self._select_home(home)

    def _unlink_home(self, home):
        if any(t.home == home and t.status not in FINAL for t in self.tasks.values()):
            messagebox.showwarning(self.t("account_title"), self.t("profile_busy"), parent=self.dialog)
            return
        self.cfg["account_homes"].remove(home)
        if pathlib.Path(home).parent == pathlib.Path(CODEX_DIR) / "auto-resume-accounts":
            self.cfg["switch_excluded"].append(home)
        save_config(self.cfg)
        self.last_account = None
        self.refresh_data()

    def _login_account(self):
        if not find_codex_executable():
            messagebox.showerror(self.t("missing"), self.t("cli_help"), parent=self.dialog)
            return
        try:
            base = os.path.join(CODEX_DIR, "auto-resume-accounts")
            os.makedirs(base, mode=0o700, exist_ok=True)
            home = tempfile.mkdtemp(prefix="codex-", dir=base)
        except OSError as exc:
            messagebox.showerror(self.t("account_title"), str(exc), parent=self.dialog)
            return
        self.pending_login = "home:" + home
        self._select_home(home)
        self._account_terminal(home, home, ["login"])

    def _new_session(self):
        self._check_account_files()
        account = self._selected_group()
        if not account:
            return
        folder = filedialog.askdirectory(parent=self.dialog, title=self.t("pick_project"), mustexist=True)
        if folder:
            home = account.get("home")
            flags = ["--no-daemon"] if home else []
            self._account_terminal(home, folder, [*flags, "--cd", folder])

    def open_task_project(self, task):
        """Review project trust in the selected CLI without replaying the task."""
        if task.identity or task.home:
            current = get_live_auth_info(task.home)
            if not current or not current["is_live"] or identity(current) != task.identity:
                messagebox.showerror(self.t("account_error"), self.t("account_changed", task.task_id), parent=self.root)
                return
        cwd = task.thread["cwd"]
        if not os.path.isdir(cwd):
            messagebox.showerror(self.t("failed"), self.t("missing_project", task.task_id), parent=self.root)
            return
        home = task.home or (CODEX_DIR if task.identity else None)
        self._account_terminal(home, cwd, ["--no-daemon", "--cd", os.path.abspath(cwd)])

    def _account_terminal(self, home, cwd, args):
        codex = find_codex_executable()
        if not codex:
            messagebox.showerror(self.t("missing"), self.t("cli_help"), parent=self.dialog)
            return
        win = self.dialog

        def start():
            proc = launch_terminal(codex, cwd, args, account_env(system_tool_env(), home))
            if proc is not None:
                threading.Thread(target=proc.wait, daemon=True).start()

        def done(result):
            if self.dialog is win and isinstance(result, Exception):
                messagebox.showerror(self.t("account_title"), self.t("terminal_error"), parent=win)

        self._background(start, done)

    def refresh_data(self):
        self.data_version += 1
        version = self.data_version
        homes = tuple(self.cfg["account_homes"])
        self.refresh.configure(state="disabled")
        self.acc_combo.configure(state="disabled")
        self.account_btn.configure(state="disabled")
        self.history_bar.pack_forget()
        self.local_recents = []
        self.all_threads = []
        self._cancel_scan()
        self.tree.delete(*self.tree.get_children())
        self.empty_sessions.configure(text=self.t("loading"))
        self.empty_sessions.place(relx=.5, rely=.5, anchor="center")
        self._preview()

        def loaded(result):
            if not self.dialog or version != self.data_version:
                return
            self.refresh.configure(state="normal")
            self.account_btn.configure(state="normal")
            if isinstance(result, Exception):
                messagebox.showerror(self.t("warning"), self.t("error", str(result)), parent=self.dialog)
                result = ([], {}, [])
            self.accounts, self.sessions_by_home, self.local_recents = result
            self._show_accounts()

        def load():
            accounts = account_catalog(homes)
            sessions = collect_sessions(account_profiles(accounts), load_recent_threads, CODEX_DIR)
            recents = (read_threads(STATE_DB, 150, recents=True)
                       if any(session_owner(p) for p in account_profiles(accounts)) else [])
            return accounts, sessions, recents

        self._background(load, loaded)

    def _account_hint(self):
        if self.refresh.instate(["disabled"]):
            return "loading"
        if self.pending_login and self.last_account == self.pending_login:
            return "login_needed"
        return "choose_account" if self.last_account and self.accounts else "no_account"

    def _show_accounts(self):
        labels = account_labels(self.accounts)
        selected = None
        task = self.source_task
        for i, group in enumerate(self.accounts):
            if any(p["key"] == self.last_account for p in group["profiles"]):
                if task and task.account_key == self.last_account and task.identity and identity(group) != task.identity:
                    continue
                selected = i
                break

        self.acc_combo.configure(values=labels, state="readonly" if labels else "disabled")
        if selected is not None or (labels and not self.last_account):
            self.acc_combo.current(selected or 0)
            self.pending_login = None
        else:
            # Losing a selected login must never move the draft to another user.
            self.acc_combo.set(self.t(self._account_hint()))
        self._account_changed(keep_selection=True)

    def _check_account_files(self):
        # Recheck on opening the list or submitting a draft.
        available = []
        for account in account_profiles(self.accounts):
            if account["source"] == "default":
                available.append(account)
                continue
            current = get_live_auth_info(account.get("home"))
            if current and current["is_live"] and identity(current) == identity(account):
                available.append(current)
        groups = group_accounts(available)
        if self.accounts != groups:
            self.accounts = groups
            self._show_accounts()

    def _account_changed(self, event=None, *, keep_selection=False):
        # Tk highlights the entire value after a mouse or keyboard selection.
        # Keep the address legible when focus moves to a different control.
        self.acc_combo.selection_clear()
        self.acc_combo.icursor(0)
        self.acc_combo.xview_moveto(0)
        group = self._selected_group()
        profiles = group["profiles"] if group else []
        sender = next((p for p in profiles if session_owner(p)), None)
        can_share = bool(sender and self.local_recents)
        show_local = can_share and self.history_scope.get() == "local"
        if can_share:
            self.history_bar.pack(fill="x", before=self.search_row, pady=(self.p(6), 0))
        else:
            self.history_bar.pack_forget()
        task = self.source_task
        sessions = {}
        self.thread_profiles = {}
        # A session may be indexed in more than one directory. Prefer its
        # previous binding when editing or refreshing, even for identical IDs.
        for profile in sorted(profiles, key=lambda p: p["key"] != self.last_account):
            home = profile.get("home")
            threads = self.sessions_by_home.get(home, [])
            if can_share and not home:
                # Recents binds unattributed rows to the chosen sender.
                threads = [t for t in threads if t.get("owner")]
            if (task and task.home == home and (not task.identity or task.identity == identity(profile))
                    and (not task.thread.get("resume_as") or
                         (show_local and task.thread["resume_as"] == session_owner(profile)))
                    and not any(th["id"] == task.thread["id"] for th in threads)):
                threads = [task.thread, *threads]
            for thread in threads:
                tid = thread["id"]
                if tid not in sessions:
                    sessions[tid] = thread
                    self.thread_profiles[tid] = profile
        if show_local:
            for thread in other_local_sessions(self.local_recents, sender):
                tid = thread["id"]
                if tid not in sessions:
                    sessions[tid] = thread
                    self.thread_profiles[tid] = sender
        self.all_threads = list(sessions.values())
        if show_local or len(profiles) > 1:
            self.all_threads.sort(key=lambda th: th["updated_at"] or 0, reverse=True)
        if event and self.search_var.get():
            self.search_var.set("")
        else:
            self._apply_thread_filter(keep_selection=keep_selection)

    def _apply_thread_filter(self, *, keep_selection=False):
        keyword = self.search_var.get().strip().casefold()
        self.filtered_threads = [t for t in self.all_threads if not keyword or any(
            keyword in t.get(k, "").casefold() for k in ("id", "title", "original_title", "cwd"))]
        old = self.tree.get_children()
        if old:
            self.tree.delete(*old)
        # Don't redirect a draft to the first row if its target disappeared.
        selected = None if keep_selection and self.last_thread else "0"
        for i, thread in enumerate(self.filtered_threads):
            if thread["id"] == self.last_thread:
                selected = str(i)
            updated = (datetime.datetime.fromtimestamp(thread["updated_at"]).strftime("%m-%d %H:%M")
                       if thread["updated_at"] else "—")
            self.tree.insert("", "end", iid=str(i), tags=("alternate",) if i % 2 else (), values=(
                thread["title"] or thread["id"], os.path.basename(thread["cwd"]) or thread["cwd"], updated))
        if self.filtered_threads:
            self.empty_sessions.place_forget()
            if selected is not None:
                self.tree.selection_set(selected)
                self.tree.focus(selected)
                self.tree.see(selected)
        else:
            account = self._selected_account()
            if not account:
                hint = "account_import_hint"
            elif keyword:
                hint = "no_matches"
            else:
                hint = "profile_empty" if account.get("home") else "empty_hint"
            self.empty_sessions.configure(text=self.t(hint))
            self.empty_sessions.place(relx=.5, rely=.5, anchor="center")
        self.on_selection_change()

    def _selected_thread(self):
        selection = self.tree.selection()
        return self.filtered_threads[int(selection[0])] if selection else None

    def _selected_group(self):
        index = self.acc_combo.current()
        return self.accounts[index] if 0 <= index < len(self.accounts) else None

    def _selected_account(self):
        group = self._selected_group()
        if not group:
            return None
        thread = self._selected_thread()
        if thread:
            return self.thread_profiles[thread["id"]]
        return group["profiles"][0]

    def _row_changed(self, event):
        if self.dialog and event.widget == self.tree:
            thread = self._selected_thread()
            if thread and thread["id"] != self.selected_id:
                self.on_selection_change()

    def on_selection_change(self, event=None):
        self._cancel_scan()
        self.reset_info = None
        self.quota_label.configure(text="")
        self.checking = False
        account, thread = self._selected_account(), self._selected_thread()
        if account:
            self.last_account = account["key"]
        if not thread:
            self.selected_id = None
            self.id_label.configure(text="\n\n")
            self.detect_label.configure(text="—")
            self._preview()
            return
        self.selected_id = self.last_thread = thread["id"]
        updated = fmt_ts(thread["updated_at"]) if thread["updated_at"] else "—"
        detail = f"{self.t('updated')}  {updated}"
        self.id_label.configure(text=f"{detail}\n{thread['cwd']}\n{thread['id']}", foreground=MUTED)
        self.checking = self.mode.get() == "reset"
        self._update_detection_label(thread)
        self._preview()
        if self.checking:
            version = self.scan_version
            matched = None
            if thread.get("owner") or session_owner(account):
                # A foreign session's last quota event may belong to a different
                # account, even if the subscriptions have identical plan names.
                owner = thread.get("resume_as") or thread.get("owner")
                matched = tuple(t["rollout_path"] for t in self.all_threads
                                if not t.get("resume_as") and t.get("owner") == owner and t.get("rollout_path"))
            only = self.only_selected_var.get()
            request = (version, thread, account["plan_type"] if account else None, only,
                       account.get("home") if account else None, matched)
            self.scan_timer = self.root.after(110, self._start_scan, request)

    def _start_scan(self, request):
        self.scan_timer = None
        version, thread, plan, only, home, matched = request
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
                    if info:
                        remaining = remaining_percent(info.get("used_percent"))
                        quota = self.t("quota_unknown") if remaining is None else self.t("remaining", remaining)
                        if info.get("plan_type"):
                            quota += "  ·  " + info["plan_type"]
                        self.quota_label.configure(text=quota)
                self._update_detection_label(thread)
                self._preview()
            if self.scan_pending:
                pending, self.scan_pending = self.scan_pending, None
                self._start_scan(pending)

        path = None if thread.get("resume_as") else thread["rollout_path"]
        self._background(lambda: detect_next_reset(path, plan, only,
                                                   lambda: version != self.scan_version, home, matched), done)

    def _update_detection_label(self, thread):
        busy = session_locked(thread, (self._selected_account() or {}).get("home"), self.cfg["account_homes"])
        parts = [self.t("lock_policy" if busy else "free")]
        color = RED if busy else GREEN
        if self.editing_task and self.editing_task.status not in FINAL:
            parts.append(self.t("paused"))
        if self.mode.get() == "timer":
            parts.append(self.t("starts"))
        if self.reset_info:
            parts.append(self.t("reset_at", fmt_ts(self.reset_info["resets_at"])))
        self.detect_label.configure(text="   ·   ".join(parts), foreground=color)

    def add_task_to_queue(self):
        self._check_account_files()
        thread = self._selected_thread()
        account = self._selected_account()
        old = self.editing_task
        if not thread or not account:
            return
        home = account.get("home")
        try:
            retries, delay = int(self.retries.get()), int(self.retry_delay.get())
            if not (0 <= retries <= 5 and 5 <= delay <= 300):
                raise ValueError
        except ValueError:
            if not self.open_cli_var.get():
                messagebox.showwarning(self.t("options"), self.t("invalid_options"), parent=self.dialog)
                return
            # Ignore unfinished edits in hidden retry controls.
            retries = self.source_task.max_retries if self.source_task else self.cfg["max_retries"]
            delay = self.source_task.retry_delay if self.source_task else self.cfg["retry_delay_seconds"]
        if not self.message.get("1.0", "end-1c").strip():
            messagebox.showwarning(self.t("warning"), self.t("no_text"), parent=self.dialog)
            self.message.focus_set()
            return
        if not find_codex_executable():
            self._cli_checked(None)
            messagebox.showerror(self.t("missing"), self.t("cli_help"), parent=self.dialog)
            return
        if thread.get("resume_as"):
            # Pin the selection on the queued copy. The task must never drift
            # to the current global login or to a different Recents entry.
            sender = session_owner(account)
            if not sender or sender != thread["resume_as"]:
                self.refresh_data()
                return
            thread = dict(thread, confirmed_for=sender)
        stamp, error = self._time()
        if error or account.get("expires", math.inf) <= stamp:
            self._preview()
            return
        if (thread.get("owner") or thread.get("shared_history")) and not still_owned(thread, account, CODEX_DIR):
            messagebox.showwarning(self.t("warning"), self.t("stale_draft"), parent=self.dialog)
            self.refresh_data()
            return
        project = task_project(thread, home)
        if project.mode == "missing_project":
            messagebox.showwarning(self.t("warning"), self.t("folder_gone", thread["cwd"]), parent=self.dialog)
            return
        if not self.open_cli_var.get():
            if project.mode in ("cli_untrusted", "cli_config"):
                messagebox.showwarning(self.t("warning"), error_text(project.mode, self.lang), parent=self.dialog)
                return
            if project.mode == "ask":
                if not messagebox.askyesno(self.t("project_review"), self.t("project_once", project.directory[0]),
                                           default="no", parent=self.dialog):
                    return
                project = ProjectCheck(project.directory, "approved")
                # A directory review can outlast an immediate deadline or a
                # short-lived login. Recompute the schedule before queuing.
                stamp, error = self._time()
                if error or account.get("expires", math.inf) <= stamp:
                    self._preview()
                    return
        text = self.message.get("1.0", "end-1c").strip()
        email = account["email"]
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
                             account_key=account["key"],
                             home=home, identity=identity(account) if account["source"] != "default" else None,
                             only_selected=self.only_selected_var.get(), buffer_seconds=buffer,
                             open_cli=self.open_cli_var.get(), project=project)
        if not old:
            self.cfg.update(text=text if self.custom_message or self.message.edit_modified() else None,
                            max_retries=retries, retry_delay_seconds=delay,
                            only_selected_session=task.only_selected, buffer_seconds=buffer,
                            open_cli=task.open_cli)
        self.tasks[tid] = task
        self._close_dialog(saved=True)
        self.q_tree.select(tid)
        self.q_tree.body.focus_set()
        self.scheduler.submit(task)

    def _selected_task(self):
        return self.tasks.get(self.q_tree.selected)

    def can_cancel_selected(self):
        task = self._selected_task()
        return task is not None and task.status in ("waiting", "retrying") and not self.dialog

    def cancel_selected_task(self):
        task = self._selected_task()
        if task and not self.dialog and self.scheduler.cancel(task):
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
        for button, enabled in ((self.cancel_btn, self.can_cancel_selected()),
                                (self.edit_btn, self.can_edit_selected()),
                                (self.duplicate_btn, self._selected_task() and not self.dialog)):
            if button.instate(["!disabled"]) != bool(enabled):
                button.configure(state="normal" if enabled else "disabled")

    def queue_row(self, task, now, locks):
        """Format visible tasks only. Check each visible session just once per refresh."""
        status = task.status
        active = status not in FINAL
        seconds = task.target_ts - now if status in ("waiting", "retrying") else 0
        session_id = task.thread["id"]
        if active and task.session_key not in locks:
            locks[task.session_key] = session_locked(task.thread, task.home, self.cfg["account_homes"])
        if task.editing and active:
            status = "editing"
        elif active and task.waiting_for_session:
            status = "session_wait"
        elif status == "waiting" and task.open_cli:
            status = "cli_queued"
        return QueueRow(
            task_id=task.task_id,
            countdown=duration(seconds),
            session=task.thread["title"] or session_id,
            message=task.summary,
            scheduled=datetime.datetime.fromtimestamp(task.target_ts).strftime("%H:%M:%S"),
            account=task.account_email,
            status=status,
            active=active, urgent=0 < seconds <= 60,
            busy=active and locks[task.session_key],
            has_error=bool(task.failure_reason),
        )

    def _render_queue(self):
        rows = sorted(self.tasks.values(), key=lambda t: (t.status in FINAL, t.target_ts))
        active = sum(t.status not in FINAL for t in rows)
        self.q_tree.update_rows(rows)
        counts = self.t("counts", active, len(rows)-active, len(rows))
        # The existing queue tick restores the counts without another timer or a popup.
        if self.copy_notice:
            tid, until = self.copy_notice
            if tid in self.tasks and time.monotonic() < until:
                counts = self.t("copied", tid)
            else:
                self.copy_notice = None
        if self.counts.cget("text") != counts:
            self.counts.configure(text=counts)
        self._queue_buttons()

    def _tick(self):
        self._watch_switch()
        self.local_time.set(time.strftime("%H:%M:%S", time.localtime(time.time())))
        if self.tasks:
            self._render_queue()
        if self.dialog:
            now = time.time()
            if not self.refresh.instate(["disabled"]) and any(
                    a.get("expires", math.inf) <= now for a in account_profiles(self.accounts)):
                self.accounts = group_accounts(a for a in account_profiles(self.accounts)
                                               if a.get("expires", math.inf) > now)
                self._show_accounts()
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
        try:
            self._send_attempt(task)
        except Exception:
            # The outcome may be unknown. Never schedule a second message here.
            if task.status not in FINAL:
                task.failure_reason = "internal_error"
                task.status = "failed"
                send_desktop_notification(self.t("app"), self.t("internal_error", task.task_id))
            raise

    def _send_attempt(self, task):
        tid = task.task_id
        thread = task.thread
        short_id = thread["id"][:8]

        def finish(status, key, *args):
            task.failure_reason = None if status in ("done", "in_cli") else key
            task.status = status
            if key in ERROR_CODES:
                message = f"#{tid} · {error_text(key, self.lang)}"
            else:
                message = self.t(key, *args)
            send_desktop_notification(self.t("app") + " · " + self.t(status), message)

        codex = find_codex_executable()
        if not codex:
            finish("failed", "cli_lost", tid)
            return

        flags = []

        def validate_sender():
            nonlocal flags
            current = None
            if task.identity or task.home:
                current = get_live_auth_info(task.home)
                if not current or not task.identity or identity(current) != task.identity or not current["is_live"]:
                    finish("account_error", "account_changed", tid)
                    return False
            if thread.get("owner") or thread.get("shared_history"):
                if not task.identity or not still_owned(thread, current, CODEX_DIR):
                    finish("account_error", "history_changed", tid)
                    return False
            project = task_project(thread, task.home)
            if project.mode == "missing_project":
                finish("failed", "missing_project", tid)
                return False
            if task.project and project.directory != task.project.directory:
                finish("failed", "history_changed", tid)
                return False
            if not task.open_cli:
                flags = project_args(project, task.project)
                if flags is None:
                    finish("failed", "cli_config" if project.mode == "cli_config" else "cli_untrusted")
                    return False
            return True

        cfg = getattr(self, "cfg", {})
        if task.home and cfg.get("sync_cc_switch"):
            sync_accounts(CODEX_DIR, OAUTH_ACCOUNTS_FILE, AUTH_JSON, only_home=task.home)
        if not validate_sender():
            return
        homes = cfg.get("account_homes", ())
        if session_locked(thread, task.home, homes):
            result = release_writer(thread["id"], session_homes(thread, task.home, homes), is_thread_locked)
            if result == "shared":
                self.scheduler.wait_for_session(task)
                return
            if result not in ("free", "released", "desktop_released") or session_locked(thread, task.home, homes):
                finish("failed", "cli_locked")
                return
            if not validate_sender():
                return
        task.check_after = None
        env = account_env(system_tool_env(), task.home or (CODEX_DIR if task.identity else None))
        if thread.get("shared_history"):
            env["CODEX_SQLITE_HOME"] = CODEX_DIR
        if task.open_cli:
            try:
                proc = open_cli(codex, thread, task.text, env)
            except (OSError, ValueError, subprocess.SubprocessError):
                finish("failed", "cli_launch_error", tid)
                return
            # A terminal launch only confirms handoff. Never resend the message
            # or infer delivery from when the user closes an interactive session.
            finish("in_cli", "cli_handoff", tid)
            if proc is not None:
                proc.wait()
            return
        try:
            result = subprocess.run(
                [codex, "exec", "resume", *resume_provider_args(thread, env), *flags, thread["id"], "-"],
                # Treat even "--help" and long multi-line messages as prompt text.
                input=task.text, env=env, cwd=thread["cwd"],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            )
        except OSError as exc:
            result = None
            reason = "cli_permission" if isinstance(exc, PermissionError) else "cli_launch_error"
        if result is not None:
            if result.returncode == 0:
                finish("done", "sent", tid, short_id)
                return
            reason = classify_error(result.stderr)
            if reason in ("cli_provider", "cli_locked", "cli_credits", "cli_untrusted"):
                finish("provider_error" if reason == "cli_provider" else "failed", reason)
                return
        if task.attempts <= task.max_retries:
            self.scheduler.retry(task)
        else:
            finish("failed", reason, tid)

    def _on_close(self):
        self.scheduler.close()
        if self.poll_id is not None:
            self.root.after_cancel(self.poll_id)
        self.root.after_cancel(self.tick_id)
        self._cancel_scan()
        self.cfg.update(
            language=self.preference,
            geometry=self.root.geometry(),
        )
        save_config(self.cfg)
        self.root.destroy()


def main():
    root = tk.Tk()
    CodexAutoResumeApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
