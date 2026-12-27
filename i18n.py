"""UI language selection and the built-in English / Simplified Chinese catalog."""

import locale
import os
import subprocess
import sys


def system_language():
    """Prefer the desktop UI language over the locale used for numbers and dates."""
    if sys.platform == "win32":
        try:
            import ctypes

            language_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "zh" if language_id & 0x3FF == 0x04 else "en"
        except (AttributeError, OSError):
            pass
    if sys.platform == "darwin":
        try:
            languages = subprocess.check_output(
                ["/usr/bin/defaults", "read", "-g", "AppleLanguages"],
                text=True, timeout=1, stderr=subprocess.DEVNULL,
            )
            return language_code(languages.strip(' (\n\t"').split(",")[0])
        except (OSError, subprocess.SubprocessError, UnicodeError):
            pass
    for key in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(key):
            return language_code(os.environ[key])
    try:
        return language_code(locale.getlocale()[0] or "")
    except (ValueError, locale.Error):
        return "en"


def language_code(name):
    return "zh" if name.lower().split(":")[0].replace("-", "_").split("_")[0].split(".")[0] == "zh" else "en"


# Use stable keys for live tasks and history so changing language never changes a task.
STRINGS = {
    "new": ("Add task", "添加任务"),
    "new_title": ("Add task", "添加任务"),
    "view": ("Details", "任务详情"),
    "session_message": ("Session / Message", "会话名称 / 发送内容"),
    "time_account": ("Send time / Account", "发送时间 / 账号"),
    "counts": ("{0} active    {1} finished    {2} total", "进行中 {0}    已结束 {1}    共 {2} 项"),
    "empty": ("Queue empty. Click Add task or press Ctrl+N.", "队列为空。点击「添加任务」或按 Ctrl+N。"),
    "pick": ("1. Account and session", "1. 选择账号和会话"),
    "plan": ("2. Send time", "2. 设置发送时间"),
    "write": ("3. Message", "3. 发送内容"),
    "shortcut": ("Ctrl+N  Add task     Enter  Details", "Ctrl+N 添加任务    Enter 查看详情"),
    "delay": ("Wait after reset", "额度重置后等待"),
    "seconds": ("seconds", "秒"),
    "details": ("Task #{0}", "任务 #{0}"),
    "id": ("Session ID", "会话 ID"),
    "waiting_cli": ("Checking CLI…", "正在检查 CLI…"),
    "reset_prompt": ("Default", "恢复默认"),
    "reset_at": ("Resets {0}", "额度重置  {0}"),
    "app": ("Codex Auto Resume", "Codex 自动续聊"),
    "auto": ("Auto", "自动"),
    "en": ("English", "English"),
    "zh": ("中文", "中文"),
    "refresh": ("Refresh", "刷新"),
    "search": ("Search title, folder or ID", "搜索标题、目录或会话 ID"),
    "session": ("Session", "会话标题"),
    "folder": ("Folder", "工作目录"),
    "updated": ("Updated", "最近更新"),
    "live": ("Signed in", "当前登录"),
    "no_account": ("No signed-in account", "未检测到账号"),
    "empty_hint": ("Start a session in Codex, then refresh.", "在 Codex 中发起会话后刷新列表"),
    "no_matches": ("No matching sessions", "没有匹配的会话"),
    "clear_search": ("Clear search", "清空搜索"),
    "loading": ("Loading…", "加载中…"),
    "loaded": ("Loaded {0} accounts and {1} sessions.", "已加载 {0} 个账号和 {1} 个会话。"),
    "options": ("Settings", "设置"),
    "reset": ("After reset", "额度重置后"),
    "timer": ("Countdown", "倒计时"),
    "custom": ("Date & time", "指定时间"),
    "detect": ("Check again", "重新检测"),
    "detecting": ("Checking reset time…", "正在检测额度重置时间…"),
    "no_reset": ("Reset unknown. Choose another mode.", "未找到重置时间，请选择其他发送方式"),
    "expired": ("Reset has passed. Check again.", "重置时间已过，请重新检测"),
    "usage": ("{0:.0f}% used  ·  {1}", "已用 {0:.0f}%  ·  {1}"),
    "sending_at": ("Sends {0}", "预计发送  {0}"),
    "starts": ("Countdown starts when queued", "加入队列后开始倒计时"),
    "local": ("Local time", "本地时间"),
    "today": ("Today", "今天"),
    "tomorrow": ("Tomorrow", "明天"),
    "hour": ("h", "时"),
    "minute": ("m", "分"),
    "second": ("s", "秒"),
    "one_min": ("1 min", "1 分钟"),
    "five_hours": ("5 hrs", "5 小时"),
    "invalid_timer": ("Enter a duration greater than zero.", "请输入大于零的时长"),
    "invalid_time": ("Check date (YYYY-MM-DD) and time.", "请检查日期（年-月-日）和时间"),
    "past": ("Choose a future time.", "请选择未来的时间"),
    "invalid_buffer": ("Enter a delay of 0–600 seconds.", "请输入 0–600 秒的缓冲时间"),
    "prompt": ("Message", "发送内容"),
    "default": ("Continue", "继续"),
    "queue_add": ("Add to queue", "加入队列"),
    "now": ("Send now", "立即发送"),
    "scope": ("Only check the selected session for reset time", "仅从选中会话检测额度重置时间"),
    "retries": ("Retries", "最大重试次数"),
    "interval": ("Retry interval (seconds)", "重试间隔（秒）"),
    "invalid_options": ("Use 0–5 retries and a 5–300 second interval.", "重试次数应为 0–5，间隔应为 5–300 秒。"),
    "save": ("Save", "保存"),
    "back": ("Cancel", "取消"),
    "queue": ("Queue", "任务队列"),
    "log": ("Activity", "运行日志"),
    "cancel": ("Cancel task", "取消任务"),
    "clear": ("Clear finished", "清理已结束"),
    "account": ("Account", "账号"),
    "target": ("Scheduled", "发送时间"),
    "countdown": ("Remaining", "剩余时间"),
    "lock": ("Session lock", "会话占用"),
    "status": ("Status", "状态"),
    "busy": ("In use", "占用中"),
    "free": ("Free", "空闲"),
    "waiting": ("Waiting", "等待中"),
    "sending": ("Sending", "发送中"),
    "retrying": ("Retrying", "等待重试"),
    "done": ("Sent", "已完成"),
    "failed": ("Failed", "失败"),
    "cancelled": ("Cancelled", "已取消"),
    "ready": ("CLI ready", "CLI 就绪"),
    "missing": ("CLI not found", "未找到 CLI"),
    "install": ("Install Codex CLI", "安装 Codex CLI"),
    "installing": ("Installing {0}…", "正在安装 {0}…"),
    "need_npm": ("npm not found", "未找到 npm"),
    "npm_help": ("Install Node.js from https://nodejs.org/ and restart this app.", "请从 https://nodejs.org/ 安装 Node.js 后重启本程序。"),
    "node_confirm": ("Install Node.js and npm to continue?\n\n{0}", "安装 Codex CLI 需要 Node.js 和 npm，现在安装吗？\n\n{0}"),
    "admin": ("Administrator permission is required.", "需要管理员权限。"),
    "no_pkexec": ("pkexec not found. Run the command manually with sudo.", "未找到 pkexec，请在终端中使用 sudo 手动执行。"),
    "start_cmd": ("Running {0}", "执行命令 {0}"),
    "restart": ("Restart needed", "需重启程序"),
    "path_help": ("Check that {0} is on PATH and restart this app.", "请确认 {0} 在 PATH 中，并重启本程序。"),
    "install_error": ("Installation failed", "安装失败"),
    "installed": ("Codex CLI installed", "Codex CLI 安装成功"),
    "warning": ("Check your selection", "请检查设置"),
    "select": ("Select a session first.", "请先选择会话"),
    "cli_help": ("Codex CLI is required to send messages. Install it or check PATH.", "发送消息需要 Codex CLI，请先安装或检查 PATH。"),
    "no_text": ("Enter a message.", "请输入要发送的内容。"),
    "account_title": ("Check account", "账号提醒"),
    "account_warn": ("{0} is not the signed-in account. Switch accounts before sending. Continue?", "{0} 不是当前登录的账号，请确保发送前已切换到该账号。是否继续？"),
    "lock_title": ("Session in use", "会话被占用"),
    "lock_warn": ("Session {0} is in use. Close it in the desktop app to avoid a write conflict. Continue?", "会话 {0} 正被占用，请在桌面端关闭该会话，以免发送时出现写入冲突。是否继续？"),
    "queued": ("#{0} queued for {1} · {2} · {3} · {4!r}", "#{0} 已加入队列，计划 {1} 发送 · {2} · {3} · {4!r}"),
    "cancelled_log": ("Cancelled task #{0}.", "已取消任务 #{0}。"),
    "cli_lost": ("Task #{0}: Codex CLI not found.", "任务 #{0} 未找到 Codex CLI。"),
    "still_busy": ("#{0} · Session {1} is still in use.", "#{0} · 会话 {1} 仍被占用。"),
    "attempt": ("#{0} · Attempt {1} · codex exec resume {2} {3!r}", "#{0} · 第 {1} 次执行 · codex exec resume {2} {3!r}"),
    "output": ("#{0} · Output\n{1}", "#{0} · 输出\n{1}"),
    "sent": ("#{0} · Message sent to {1}.", "#{0} · 已发送至会话 {1}。"),
    "state_error": ("Could not save task history: {0}", "无法保存任务记录：{0}"),
    "exit": ("Exit code {0}: {1}", "退出码 {0}：{1}"),
    "conflict": ("Session {0} is in use. Close it in the desktop app and retry.", "会话 {0} 正被占用，请在桌面端关闭该会话后重试。"),
    "error": ("Error: {0}", "发生错误：{0}"),
    "retry": ("#{0} · Retrying in {1} seconds.", "#{0} · {1} 秒后重试。"),
    "exhausted": ("Task #{0} failed after {1} attempts.", "任务 #{0} 尝试 {1} 次后仍未成功。"),
    "raw": ("{0}", "{0}"),
}


def translate(language, key, *args):
    return STRINGS[key][language == "zh"].format(*args)
