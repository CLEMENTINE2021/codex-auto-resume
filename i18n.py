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


# Task states use stable keys so changing language never changes a task.
STRINGS = {
    "new": ("Add task", "添加任务"),
    "new_title": ("Add task", "添加任务"),
    "edit": ("Edit task", "编辑任务"),
    "duplicate": ("Duplicate task", "复制任务"),
    "duplicate_title": ("Copy of task #{0}", "复制任务 #{0}"),
    "copy_message": ("Copy message", "复制发送内容"),
    "copied": ("Copied the full message from task #{0}", "已复制任务 #{0} 的完整消息"),
    "remove": ("Remove from queue", "移出队列"),
    "editing": ("Editing", "编辑中"),
    "edit_title": ("Edit task #{0}", "编辑任务 #{0}"),
    "requeue": ("Requeue", "重新排队"),
    "paused": ("Sending paused while editing", "编辑期间暂停发送"),
    "overdue": ("The original send time has passed. Discard changes and send the original message now?", "原发送时间已过。放弃修改并立即发送原消息吗？"),
    "choose_account": ("Original account unavailable. Select an account.", "原账号不可用，请重新选择账号。"),
    "session_message": ("Session / Message", "会话名称 / 发送内容"),
    "counts": ("{0} active    {1} finished    {2} total", "进行中 {0}    已结束 {1}    共 {2} 项"),
    "empty": ("No tasks in the queue", "任务队列为空"),
    "empty_queue_hint": ("Click Add task or press {0}+N to schedule a message.",
                         "点击「添加任务」或按 {0}+N 安排发送消息"),
    "pick": ("Account and session", "选择账号和会话"),
    "plan": ("Send time", "设置发送时间"),
    "write": ("Message", "发送内容"),
    "shortcut": ("{0}+N  Add task     Right-click / F2  Edit", "{0}+N 添加任务    右键 / F2 编辑任务"),
    "delay": ("Wait after reset", "额度重置后等待"),
    "seconds": ("seconds", "秒"),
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
    "clear_search": ("Clear", "清空"),
    "loading": ("Loading…", "加载中…"),
    "options": ("Settings", "设置"),
    "reset": ("After reset", "额度重置后"),
    "timer": ("Countdown", "倒计时"),
    "custom": ("Date & time", "指定时间"),
    "detect": ("Check again", "重新检测"),
    "detecting": ("Checking reset time…", "正在检测额度重置时间…"),
    "no_reset": ("Reset unknown. Choose another mode.", "未找到重置时间，请选择其他发送方式"),
    "expired": ("Reset has passed. Check again.", "重置时间已过，请重新检测"),
    "remaining": ("{0:g}% remaining", "剩余 {0:g}%"),
    "quota_unknown": ("Remaining quota unknown", "剩余额度未知"),
    "sending_at": ("Sends {0}", "预计发送  {0}"),
    "starts": ("Countdown starts when queued", "加入队列后开始倒计时"),
    "local": ("Local time", "本地时间"),
    "today": ("Today", "今天"),
    "tomorrow": ("Tomorrow", "明天"),
    "day": ("d", "天"),
    "hour": ("h", "时"),
    "minute": ("m", "分"),
    "second": ("s", "秒"),
    "one_min": ("1 min", "1 分钟"),
    "five_hours": ("5 hrs", "5 小时"),
    "invalid_timer": ("Enter a duration greater than zero.", "请输入大于零的时长"),
    "invalid_time": ("Check date (YYYY-MM-DD) and time.", "请检查日期（年-月-日）和时间"),
    "past": ("Choose a future time.", "请选择未来的时间"),
    "invalid_buffer": ("Enter a delay of 0–600 seconds.", "请输入 0–600 秒的缓冲时间"),
    "default": ("Continue", "继续"),
    "queue_add": ("Add to queue", "加入队列"),
    "now": ("Send now", "立即发送"),
    "now_hint": ("Click Confirm send to send the message without waiting for a reset.", "点击「确认发送」后立即发送，无需等待额度重置。"),
    "confirm_send": ("Confirm send", "确认发送"),
    "scope": ("Check selected session only", "仅检测选中会话的重置时间"),
    "retries": ("Retries", "最大重试次数"),
    "interval": ("Retry interval (s)", "重试间隔（秒）"),
    "invalid_options": ("Use 0–5 retries and a 5–300 second interval.", "重试次数应为 0–5，间隔应为 5–300 秒。"),
    "save": ("Save", "保存"),
    "back": ("Cancel", "取消"),
    "queue": ("Queue", "任务队列"),
    "cancel": ("Cancel task", "取消任务"),
    "clear": ("Clear all finished tasks ({0})", "清理全部已结束任务（{0}）"),
    "account": ("Account", "账号"),
    "countdown": ("Remaining / Send time", "剩余时间 / 发送时间"),
    "status": ("Status", "状态"),
    "busy": ("Session in use", "会话被占用"),
    "free": ("Session available", "会话空闲"),
    "waiting": ("Waiting", "等待中"),
    "sending": ("Sending", "发送中"),
    "retrying": ("Retrying", "等待重试"),
    "done": ("Sent", "已完成"),
    "failed": ("Failed", "失败"),
    "ready": ("CLI ready", "CLI 就绪"),
    "missing": ("CLI not found", "未找到 CLI"),
    "install": ("Install Codex CLI", "安装 Codex CLI"),
    "installing": ("Installing {0}…", "正在安装 {0}…"),
    "need_npm": ("npm not found", "未找到 npm"),
    "npm_help": ("Install Node.js from https://nodejs.org/ and restart this app.", "请从 https://nodejs.org/ 安装 Node.js 后重启本程序。"),
    "node_confirm": ("Install Node.js and npm to continue?\n\n{0}", "安装 Codex CLI 需要 Node.js 和 npm，现在安装吗？\n\n{0}"),
    "admin": ("Administrator permission is required.", "需要管理员权限。"),
    "no_pkexec": ("pkexec not found. Run the command manually with sudo.", "未找到 pkexec，请在终端中使用 sudo 手动执行。"),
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
    "cli_lost": ("Task #{0}: Codex CLI not found.", "任务 #{0} 未找到 Codex CLI。"),
    "sent": ("#{0} · Message sent to {1}.", "#{0} · 已发送至会话 {1}。"),
    "state_error": ("Could not save task history: {0}", "无法保存任务记录：{0}"),
    "exit": ("Exit code {0}: {1}", "退出码 {0}：{1}"),
    "conflict": ("Session {0} is in use. Close it in the desktop app and retry.", "会话 {0} 正被占用，请在桌面端关闭该会话后重试。"),
    "error": ("Error: {0}", "发生错误：{0}"),
    "exhausted": ("Task #{0} failed after {1} attempts.", "任务 #{0} 尝试 {1} 次后仍未成功。"),
}


def translate(language, key, *args):
    return STRINGS[key][language == "zh"].format(*args)
