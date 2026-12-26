#!/usr/bin/env python3
"""Codex 额度刷新自动续聊 GUI 工具（全功能优化版，跨平台，无需 cc-switch）。"""

import base64
import datetime
import glob
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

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

TZ_LOCAL = datetime.datetime.now().astimezone().tzinfo

DEFAULT_CONFIG = {
    "text": "继续",
    "buffer_seconds": 30,
    "only_selected_session": False,
    "max_retries": 1,
    "retry_delay_seconds": 20,
    "geometry": "920x700",
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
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
            script = f'display notification {json.dumps(message)} with title {json.dumps(title)}'
            subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif os.name == "nt":
            ps = (
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
                "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
                f"$x = $t.GetElementsByTagName('text'); $x.Item(0).AppendChild($t.CreateTextNode({json.dumps(title)})) > $null;"
                f"$x.Item(1).AppendChild($t.CreateTextNode({json.dumps(message)})) > $null;"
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
    return datetime.datetime.fromtimestamp(ts, tz=TZ_LOCAL).strftime("%Y-%m-%d %H:%M:%S")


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
    if not path or not os.path.exists(path):
        return None
    latest = None
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if '"rate_limits"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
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


def detect_next_reset(rollout_path: str | None, plan_type: str | None, only_selected_session: bool = False):
    info = find_latest_reset_in_file(rollout_path, plan_type)
    if info or only_selected_session:
        return info
    files = sorted(glob.glob(SESSIONS_GLOB, recursive=True), key=os.path.getmtime, reverse=True)
    best = None
    for path in files[:50]:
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


def run_command_elevated(cmd: list[str]) -> tuple[int, str, str]:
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
    return 127, "", "未找到 pkexec，请在终端中使用 sudo 手动执行。"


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
        self.status = "等待中"
        self.stop_event = threading.Event()
        self.state_key = f"{account_email}:{thread['id']}:{target_ts}"


class CodexAutoResumeApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.root.title("Codex 额度刷新自动续聊 (全功能版)")
        self.root.geometry(self.cfg.get("geometry", "920x700"))
        self.root.minsize(780, 580)

        self.accounts: list[dict] = []
        self.all_threads: list[dict] = []
        self.filtered_threads: list[dict] = []
        self.tasks: dict[str, ScheduledTask] = {}
        self.task_counter = 0

        self._build_ui()
        self.refresh_data()
        self.root.after(200, self._check_codex_on_startup)
        self.root.after(3000, self._periodic_status_tick)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        pad = {"padx": 10, "pady": 5}

        # 1. 账号选择
        acc_frame = ttk.LabelFrame(self.root, text="1. 选择账号")
        acc_frame.pack(fill="x", **pad)

        self.acc_var = tk.StringVar()
        self.acc_combo = ttk.Combobox(acc_frame, textvariable=self.acc_var, state="readonly", width=60)
        self.acc_combo.pack(side="left", fill="x", expand=True, padx=8, pady=6)
        self.acc_combo.bind("<<ComboboxSelected>>", lambda e: self.on_selection_change())

        self.only_selected_var = tk.BooleanVar(value=bool(self.cfg.get("only_selected_session", False)))
        ttk.Checkbutton(
            acc_frame,
            text="仅从选中会话检测刷新时间",
            variable=self.only_selected_var,
            command=self.on_selection_change,
        ).pack(side="left", padx=6)

        ttk.Button(acc_frame, text="刷新列表", command=self.refresh_data).pack(side="right", padx=8, pady=6)

        # 2. 会话列表 + 搜索
        th_frame = ttk.LabelFrame(self.root, text="2. 选择会话（支持标题 / ID / 目录搜索）")
        th_frame.pack(fill="both", expand=True, **pad)

        search_bar = ttk.Frame(th_frame)
        search_bar.pack(fill="x", padx=8, pady=(6, 2))
        ttk.Label(search_bar, text="搜索:").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._apply_thread_filter())
        ttk.Entry(search_bar, textvariable=self.search_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(search_bar, text="清空", command=lambda: self.search_var.set("")).pack(side="left")

        cols = ("updated", "title", "id", "cwd")
        self.tree = ttk.Treeview(th_frame, columns=cols, show="headings", height=7, selectmode="browse")
        self.tree.heading("updated", text="最后更新")
        self.tree.heading("title", text="会话标题")
        self.tree.heading("id", text="会话 ID")
        self.tree.heading("cwd", text="工作目录")
        self.tree.column("updated", width=140, anchor="w")
        self.tree.column("title", width=290, anchor="w")
        self.tree.column("id", width=220, anchor="w")
        self.tree.column("cwd", width=200, anchor="w")

        vsb = ttk.Scrollbar(th_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=6)
        vsb.pack(side="right", fill="y", padx=(0, 8), pady=6)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_selection_change())

        # 3. 时间、文本与重试配置
        cfg_frame = ttk.LabelFrame(self.root, text="3. 刷新时间、文本与重试策略")
        cfg_frame.pack(fill="x", **pad)

        row1 = ttk.Frame(cfg_frame)
        row1.pack(fill="x", padx=8, pady=4)
        ttk.Label(row1, text="目标时间:").pack(side="left")
        self.time_var = tk.StringVar()
        ttk.Entry(row1, textvariable=self.time_var, width=20).pack(side="left", padx=6)
        ttk.Button(row1, text="重新检测", command=self.on_selection_change).pack(side="left", padx=2)
        ttk.Button(row1, text="设为+1分钟", command=lambda: self._set_relative_time(60)).pack(side="left", padx=2)
        ttk.Button(row1, text="设为+5小时", command=lambda: self._set_relative_time(5 * 3600)).pack(side="left", padx=2)
        self.detect_info_var = tk.StringVar(value="尚未检测")
        self.detect_label = ttk.Label(row1, textvariable=self.detect_info_var, foreground="#555")
        self.detect_label.pack(side="left", padx=8)

        row2 = ttk.Frame(cfg_frame)
        row2.pack(fill="x", padx=8, pady=(2, 6))
        ttk.Label(row2, text="发送文本:").pack(side="left")
        self.text_var = tk.StringVar(value=str(self.cfg.get("text", "继续")))
        ttk.Entry(row2, textvariable=self.text_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Label(row2, text="缓冲(s):").pack(side="left")
        self.buffer_var = tk.IntVar(value=int(self.cfg.get("buffer_seconds", 30)))
        ttk.Spinbox(row2, from_=0, to=600, textvariable=self.buffer_var, width=5).pack(side="left", padx=4)
        ttk.Label(row2, text="重试:").pack(side="left")
        self.retry_var = tk.IntVar(value=int(self.cfg.get("max_retries", 1)))
        ttk.Spinbox(row2, from_=0, to=5, textvariable=self.retry_var, width=3).pack(side="left", padx=4)
        ttk.Label(row2, text="间隔(s):").pack(side="left")
        self.retry_delay_var = tk.IntVar(value=int(self.cfg.get("retry_delay_seconds", 20)))
        ttk.Spinbox(row2, from_=5, to=300, textvariable=self.retry_delay_var, width=4).pack(side="left", padx=4)

        # 操作按钮栏
        btn_frame = ttk.Frame(self.root)
        btn_frame.pack(fill="x", padx=10, pady=4)

        ttk.Button(btn_frame, text="加入等待队列", command=self.add_task_to_queue).pack(side="left", padx=(0, 6))
        ttk.Button(btn_frame, text="立即发送（测试）", command=self.send_now).pack(side="left", padx=4)
        ttk.Button(btn_frame, text="取消选中任务", command=self.cancel_selected_task).pack(side="left", padx=4)
        ttk.Button(btn_frame, text="清理已完成", command=self.clear_finished_tasks).pack(side="left", padx=4)

        self.install_btn = ttk.Button(btn_frame, text="一键安装 Codex CLI", command=self.install_codex_cli)
        self.install_btn.pack(side="left", padx=6)

        self.status_var = tk.StringVar(value="状态: 待机")
        ttk.Label(btn_frame, textvariable=self.status_var, font=("sans-serif", 9, "bold")).pack(side="right", padx=6)

        # 4. 多任务队列
        q_frame = ttk.LabelFrame(self.root, text="4. 任务队列")
        q_frame.pack(fill="x", **pad)

        q_cols = ("tid", "account", "session", "target", "countdown", "lock", "status")
        self.q_tree = ttk.Treeview(q_frame, columns=q_cols, show="headings", height=5, selectmode="browse")
        self.q_tree.heading("tid", text="#")
        self.q_tree.heading("account", text="账号")
        self.q_tree.heading("session", text="会话 ID")
        self.q_tree.heading("target", text="目标时间")
        self.q_tree.heading("countdown", text="倒计时")
        self.q_tree.heading("lock", text="占用")
        self.q_tree.heading("status", text="状态")
        self.q_tree.column("tid", width=40, anchor="center")
        self.q_tree.column("account", width=180, anchor="w")
        self.q_tree.column("session", width=210, anchor="w")
        self.q_tree.column("target", width=135, anchor="w")
        self.q_tree.column("countdown", width=85, anchor="center")
        self.q_tree.column("lock", width=70, anchor="center")
        self.q_tree.column("status", width=90, anchor="center")
        self.q_tree.pack(fill="x", padx=8, pady=6)

        # 5. 运行日志
        log_frame = ttk.LabelFrame(self.root, text="运行日志")
        log_frame.pack(fill="both", expand=False, **pad)
        self.log_box = scrolledtext.ScrolledText(log_frame, height=8, state="disabled")
        self.log_box.pack(fill="both", expand=True, padx=8, pady=6)

    def _on_close(self):
        self.cfg.update(
            {
                "text": self.text_var.get(),
                "buffer_seconds": int(self.buffer_var.get()),
                "only_selected_session": bool(self.only_selected_var.get()),
                "max_retries": int(self.retry_var.get()),
                "retry_delay_seconds": int(self.retry_delay_var.get()),
                "geometry": self.root.geometry(),
            }
        )
        save_config(self.cfg)
        for t in self.tasks.values():
            t.stop_event.set()
        self.root.destroy()

    def log(self, msg: str):
        ts = datetime.datetime.now(tz=TZ_LOCAL).strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"

        def _append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line)
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        self.root.after(0, _append)

    def refresh_data(self):
        self.accounts = load_accounts()
        acc_labels = []
        default_idx = 0
        for i, a in enumerate(self.accounts):
            live = " [当前登录]" if a["is_live"] else ""
            src = "auth.json" if a.get("source") == "auth.json" else "cc-switch"
            acc_labels.append(f"{a['email']} (plan={a['plan_type']}, {src}){live}")
            if a["is_live"]:
                default_idx = i
        self.acc_combo["values"] = acc_labels
        if acc_labels:
            self.acc_combo.current(default_idx)

        self.all_threads = load_recent_threads(limit=150)
        self._apply_thread_filter()

        codex_bin = find_codex_executable()
        codex_status = f"codex={codex_bin}" if codex_bin else "⚠️ 未检测到 codex CLI"
        self.log(f"已加载 {len(self.accounts)} 个账号，{len(self.all_threads)} 个会话 | {codex_status}")
        if codex_bin:
            self.install_btn.pack_forget()
        else:
            self.install_btn.pack(side="left", padx=6)
        self.on_selection_change()

    def _apply_thread_filter(self):
        kw = self.search_var.get().strip().lower()
        if kw:
            self.filtered_threads = [
                t for t in self.all_threads
                if kw in t["title"].lower() or kw in t["id"].lower() or kw in t["cwd"].lower()
            ]
        else:
            self.filtered_threads = list(self.all_threads)

        for item in self.tree.get_children():
            self.tree.delete(item)
        for i, t in enumerate(self.filtered_threads):
            upd = fmt_ts(t["updated_at"]) if t["updated_at"] else "未知"
            self.tree.insert("", "end", iid=str(i), values=(upd, t["title"], t["id"], t["cwd"]))
        if self.filtered_threads:
            self.tree.selection_set("0")
            self.tree.focus("0")

    def _set_relative_time(self, seconds: int):
        self.time_var.set(fmt_ts(time.time() + seconds))
        self.detect_label.configure(foreground="#555")
        self.detect_info_var.set(f"已手动设为当前时间 +{seconds}s")

    def _check_codex_on_startup(self):
        if not find_codex_executable():
            self.status_var.set("状态: 未安装 codex CLI")
            ok = messagebox.askyesno(
                "未检测到 Codex CLI",
                "当前系统未检测到 codex 命令（不在 PATH 中）。\n\n"
                "你仍可浏览账号、会话与检测刷新时间，但到点自动发送功能需要安装 Codex CLI。\n\n"
                "是否现在尝试一键安装（无 npm 时会自动安装 Node.js/npm，必要时请求管理员权限）？",
            )
            if ok:
                self.install_codex_cli()

    def install_codex_cli(self):
        npm_bin = shutil.which("npm")
        if not npm_bin:
            node_cmd = detect_node_install_command()
            if not node_cmd:
                messagebox.showerror(
                    "未检测到 npm",
                    "未在 PATH 中找到 npm，且未能识别可用的自动包管理器。\n"
                    "请先安装 Node.js（https://nodejs.org/），安装完成后重启本程序再试。",
                )
                return
            cmd, need_admin = node_cmd
            ok = messagebox.askyesno(
                "未检测到 npm",
                f"未找到 npm（需要 Node.js 才能安装 Codex CLI）。\n\n"
                f"是否现在自动安装 Node.js/npm？\n将执行: {' '.join(cmd)}"
                + ("\n（需要管理员权限，稍后会弹出系统授权框）" if need_admin else ""),
            )
            if not ok:
                return
            self.install_btn.configure(state="disabled")
            self.status_var.set("状态: 正在安装 Node.js/npm...")
            self.log(f"开始安装 Node.js/npm: {' '.join(cmd)}")

            def _install_node_then_codex():
                if need_admin:
                    rc, out, err = run_command_elevated(cmd)
                else:
                    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
                    rc, out, err = r.returncode, r.stdout or "", r.stderr or ""
                if out.strip():
                    self.log(out.strip()[:400])
                if rc != 0:
                    self.log(f"Node.js/npm 安装失败 (退出码 {rc}): {err.strip()[:400]}")
                    self.root.after(0, lambda: self.status_var.set("状态: 安装失败"))
                    self.root.after(0, lambda: self.install_btn.configure(state="normal"))
                    self.root.after(0, lambda: messagebox.showerror("安装失败", f"Node.js/npm 安装失败 (退出码 {rc})\n{err.strip()[:400]}"))
                    return
                self.log("Node.js/npm 安装完成，继续安装 Codex CLI...")
                new_npm = shutil.which("npm")
                if not new_npm:
                    self.log("已安装 Node.js，但当前 PATH 尚未刷新，请重启本程序后继续安装 Codex CLI。")
                    self.root.after(0, lambda: self.status_var.set("状态: 需重启程序"))
                    self.root.after(0, lambda: self.install_btn.configure(state="normal"))
                    return
                self.root.after(0, lambda: self._run_npm_install_codex(new_npm))

            threading.Thread(target=_install_node_then_codex, daemon=True).start()
            return
        self._run_npm_install_codex(npm_bin)

    def _run_npm_install_codex(self, npm_bin: str):
        self.install_btn.configure(state="disabled")
        self.status_var.set("状态: 正在安装 codex...")
        self.log(f"开始执行: {npm_bin} install -g @openai/codex")

        def _do_install():
            try:
                result = subprocess.run(
                    [npm_bin, "install", "-g", "@openai/codex"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                out = (result.stdout or "").strip()
                err = (result.stderr or "").strip()
                if out:
                    self.log(out[:400])

                if result.returncode != 0 and any(k in err.lower() for k in ("eacces", "eperm", "permission denied")):
                    self.log("检测到权限不足，尝试请求管理员权限重新安装...")
                    rc, out2, err2 = run_command_elevated([npm_bin, "install", "-g", "@openai/codex"])
                    if out2.strip():
                        self.log(out2.strip()[:400])
                    result_rc = rc
                    err = err2.strip()
                else:
                    result_rc = result.returncode

                if result_rc == 0:
                    codex_bin = find_codex_executable()
                    if codex_bin:
                        self.log(f"安装成功: codex={codex_bin}")
                        send_desktop_notification("Codex 自动续聊", "Codex CLI 安装成功！")
                        self.root.after(0, lambda: self.status_var.set("状态: 待机"))
                        self.root.after(0, self.install_btn.pack_forget)
                        self.root.after(0, lambda: messagebox.showinfo("安装成功", f"Codex CLI 已安装:\n{codex_bin}"))
                    else:
                        self.log("npm 安装已完成，但当前 PATH 尚未刷新，请重启程序或检查全局 npm 目录。")
                        self.root.after(0, lambda: self.status_var.set("状态: 需重启程序"))
                        self.root.after(0, lambda: self.install_btn.configure(state="normal"))
                else:
                    self.log(f"安装失败 (退出码 {result_rc}): {err[:400]}")
                    self.root.after(0, lambda: self.status_var.set("状态: 安装失败"))
                    self.root.after(0, lambda: self.install_btn.configure(state="normal"))
                    self.root.after(0, lambda: messagebox.showerror("安装失败", f"退出码: {result_rc}\n{err[:400]}"))
            except Exception as e:
                self.log(f"安装异常: {e}")
                self.root.after(0, lambda: self.status_var.set("状态: 安装异常"))
                self.root.after(0, lambda: self.install_btn.configure(state="normal"))

        threading.Thread(target=_do_install, daemon=True).start()

    def _get_selected_account(self):
        idx = self.acc_combo.current()
        if 0 <= idx < len(self.accounts):
            return self.accounts[idx]
        return None

    def _get_selected_thread(self):
        sel = self.tree.selection()
        if not sel:
            return None
        idx = int(sel[0])
        if 0 <= idx < len(self.filtered_threads):
            return self.filtered_threads[idx]
        return None

    def on_selection_change(self):
        acc = self._get_selected_account()
        th = self._get_selected_thread()
        if not th:
            return
        plan_type = acc["plan_type"] if acc else None
        info = detect_next_reset(th["rollout_path"], plan_type, self.only_selected_var.get())
        locked = is_thread_locked(th["id"])
        lock_hint = "⚠️ 线程被占用" if locked else "线程空闲"
        if info:
            buf = int(self.buffer_var.get()) if self.buffer_var.get() >= 0 else 30
            target_ts = info["resets_at"] + buf
            self.time_var.set(fmt_ts(target_ts))
            if target_ts < time.time():
                self.detect_label.configure(foreground="#c0392b")
                self.detect_info_var.set(f"⚠️ 刷新时间已过 | {lock_hint}")
            else:
                self.detect_label.configure(foreground="#2c3e50")
                self.detect_info_var.set(f"已用 {info['used_percent']:.0f}% | {info['plan_type']} (+{buf}s) | {lock_hint}")
        else:
            self.time_var.set(fmt_ts(time.time() + 60))
            self.detect_label.configure(foreground="#555")
            self.detect_info_var.set(f"未检测到 rate_limits | {lock_hint}")

    def _periodic_status_tick(self):
        """每 3 秒刷新一次队列倒计时和线程占用状态。"""
        now = time.time()
        for tid, task in list(self.tasks.items()):
            if not self.q_tree.exists(tid):
                continue
            lock_str = "占用中" if is_thread_locked(task.thread["id"]) else "空闲"
            if task.status == "等待中":
                rem = max(0, int(task.target_ts - now))
                hrs, r = divmod(rem, 3600)
                mins, secs = divmod(r, 60)
                cd = f"{hrs:02d}:{mins:02d}:{secs:02d}"
            else:
                cd = "--"
            self.q_tree.set(tid, "countdown", cd)
            self.q_tree.set(tid, "lock", lock_str)
            self.q_tree.set(tid, "status", task.status)
        self.root.after(1000, self._periodic_status_tick)

    def _validate_and_get_params(self, ignore_time: bool = False):
        acc = self._get_selected_account()
        th = self._get_selected_thread()
        if not th:
            messagebox.showwarning("提示", "请先选择会话。")
            return None
        if not find_codex_executable():
            messagebox.showerror("缺少 Codex CLI", "未在 PATH 中找到 codex 命令，请先点击“一键安装 Codex CLI”。")
            return None
        text = self.text_var.get().strip()
        if not text:
            messagebox.showwarning("提示", "请输入要发送的文本。")
            return None
        if ignore_time:
            target_ts = int(time.time())
        else:
            try:
                dt = datetime.datetime.strptime(self.time_var.get().strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ_LOCAL)
                target_ts = int(dt.timestamp())
            except ValueError:
                messagebox.showerror("格式错误", "目标时间格式应为: YYYY-MM-DD HH:MM:SS")
                return None
        if acc and not acc["is_live"]:
            if not messagebox.askyesno(
                "账号提醒",
                f"你选择的账号 ({acc['email']}) 不是当前 ~/.codex/auth.json 登录的账号。\n请确保发送前已切换到该账号，是否继续？",
            ):
                return None
        if is_thread_locked(th["id"]):
            if not messagebox.askyesno(
                "线程被占用提醒",
                f"检测到会话 {th['id']} 当前正被其他进程占用（桌面端可能正打开着该会话）。\n如未关闭，发送时会报 thread-store conflict。\n是否仍要继续？",
            ):
                return None
        return acc, th, text, target_ts

    def add_task_to_queue(self):
        params = self._validate_and_get_params(ignore_time=False)
        if not params:
            return
        acc, th, text, target_ts = params
        acct_label = acc["email"] if acc else "unknown"
        self.task_counter += 1
        tid = str(self.task_counter)
        task = ScheduledTask(
            tid, acct_label, th, text, target_ts, int(self.retry_var.get()), int(self.retry_delay_var.get())
        )
        self.tasks[tid] = task
        self.q_tree.insert(
            "", "end", iid=tid,
            values=(tid, acct_label, th["id"], fmt_ts(target_ts), "--", "--", "等待中"),
        )
        self.log(f"已加入队列 #{tid}: {acct_label} | {th['id']} | 计划 {fmt_ts(target_ts)} | 文本={text!r}")
        self.status_var.set(f"状态: 队列中 {sum(1 for t in self.tasks.values() if t.status == '等待中')} 个任务")
        threading.Thread(target=self._run_task_worker, args=(task,), daemon=True).start()

    def send_now(self):
        params = self._validate_and_get_params(ignore_time=True)
        if not params:
            return
        acc, th, text, target_ts = params
        acct_label = acc["email"] if acc else "unknown"
        self.task_counter += 1
        tid = str(self.task_counter)
        task = ScheduledTask(tid, acct_label, th, text, target_ts, int(self.retry_var.get()), int(self.retry_delay_var.get()))
        self.tasks[tid] = task
        self.q_tree.insert("", "end", iid=tid, values=(tid, acct_label, th["id"], "立即", "00:00:00", "--", "发送中"))
        self.log(f"立即发送任务 #{tid}: {th['id']} | 文本={text!r}")
        threading.Thread(target=self._run_task_worker, args=(task,), daemon=True).start()

    def cancel_selected_task(self):
        sel = self.q_tree.selection()
        if not sel:
            return
        tid = sel[0]
        task = self.tasks.get(tid)
        if task and task.status in ("等待中", "重试等待"):
            task.stop_event.set()
            task.status = "已取消"
            self.log(f"已取消任务 #{tid}")

    def clear_finished_tasks(self):
        for tid, task in list(self.tasks.items()):
            if task.status in ("已完成", "失败", "已取消"):
                if self.q_tree.exists(tid):
                    self.q_tree.delete(tid)
                del self.tasks[tid]

    def _run_task_worker(self, task: ScheduledTask):
        while not task.stop_event.is_set():
            rem = task.target_ts - time.time()
            if rem <= 0:
                break
            task.stop_event.wait(timeout=min(1.0, max(0.1, rem)))

        if task.stop_event.is_set():
            return

        attempts = 0
        while attempts <= task.max_retries and not task.stop_event.is_set():
            attempts += 1
            task.status = "发送中"
            codex_bin = find_codex_executable()
            if not codex_bin:
                task.status = "失败"
                self.log(f"[#{task.task_id}] 失败: 未在 PATH 中找到 codex CLI")
                send_desktop_notification("Codex 自动续聊失败", f"任务 #{task.task_id}: 未找到 codex CLI")
                return

            if is_thread_locked(task.thread["id"]):
                self.log(f"[#{task.task_id}] ⚠️ 警告: 会话 {task.thread['id']} 仍处于占用状态。")

            self.log(f"[#{task.task_id}] 第 {attempts} 次执行: codex exec resume {task.thread['id']} {task.text!r}")
            try:
                run_cwd = task.thread["cwd"] if os.path.isdir(task.thread["cwd"]) else None
                res = subprocess.run(
                    [codex_bin, "exec", "resume", task.thread["id"], task.text],
                    cwd=run_cwd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                stdout_tail = "\n".join((res.stdout or "").strip().splitlines()[-4:])
                stderr_text = (res.stderr or "").strip()
                if stdout_tail:
                    self.log(f"[#{task.task_id}] 输出回显:\n{stdout_tail[:400]}")
                if res.returncode == 0:
                    task.status = "已完成"
                    state = load_run_state()
                    state[task.state_key] = int(time.time())
                    save_run_state(state)
                    self.log(f"[#{task.task_id}] 发送成功！")
                    send_desktop_notification("Codex 自动续聊成功", f"会话 {task.thread['id'][:8]} 已发送完成")
                    return

                self.log(f"[#{task.task_id}] 退出码 {res.returncode}: {stderr_text[:300]}")
                if "already has an active writer" in stderr_text or "thread-store conflict" in stderr_text:
                    task.status = "失败"
                    self.log(f"[#{task.task_id}] 原因: 线程被桌面端占用，请在桌面端关闭或切走该会话后重试。")
                    send_desktop_notification("Codex 自动续聊失败", f"会话 {task.thread['id'][:8]} 正被桌面端占用")
                    return
            except Exception as e:
                self.log(f"[#{task.task_id}] 执行异常: {e}")

            if attempts <= task.max_retries and not task.stop_event.is_set():
                task.status = "重试等待"
                self.log(f"[#{task.task_id}] 将在 {task.retry_delay} 秒后重试...")
                task.stop_event.wait(timeout=task.retry_delay)

        if not task.stop_event.is_set():
            task.status = "失败"
            send_desktop_notification("Codex 自动续聊失败", f"任务 #{task.task_id} 已达最大重试次数")


def main():
    root = tk.Tk()
    CodexAutoResumeApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
