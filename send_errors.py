"""Turn failed Codex CLI output into fixed, localizable reasons, never raw logs."""

import re


_TEXT = {
    "cli_unknown": ("CLI failed. Check the session in Codex before retrying.",
                    "CLI 发送失败，请先在 Codex 查看会话再重试。"),
    "cli_auth": ("Sign in again or update the selected account’s login.",
                 "登录失效，请更新所选账号的登录或重新登录。"),
    "cli_locked": ("Cannot release the session safely. Close it in Codex and retry.",
                   "无法安全解除占用，请在 Codex 关闭该会话后重试。"),
    "cli_credits": ("This workspace is out of credits. Ask the owner to add credits or choose another account.",
                    "工作区余额不足，请联系管理员充值或选择其他账号。"),
    "cli_provider": ("Check the session’s provider in the sending account’s config.toml.",
                     "缺少模型服务，请检查发送账号的 config.toml。"),
    "cli_untrusted": ("Open the project in Codex CLI with this account and review project trust.",
                      "项目尚未受信任，请用此账号在 Codex CLI 打开项目并检查信任设置。"),
    "cli_quota": ("Check the selected account’s limits and retry after the reset.",
                  "已达到用量限制，请查看所选账号的额度并等重置后重试。"),
    "cli_network": ("Check the network and proxy, then retry.",
                    "连接失败，请检查网络和代理后重试。"),
    "cli_model": ("Choose a model available to the selected account.",
                  "所选账号无法使用该模型，请更换可用模型。"),
    "cli_session": ("Refresh the session list and select an available session.",
                    "找不到原会话，请刷新列表并重新选择会话。"),
    "cli_config": ("Check the sending account’s config.toml and CLI version.",
                   "CLI 配置错误，请检查发送账号的 config.toml 和 CLI 版本。"),
    "cli_permission": ("Check the account’s access and project permissions.",
                       "访问被拒绝，请检查账号和项目权限。"),
}
ERROR_CODES = frozenset(_TEXT)


def error_text(code: str, lang: str) -> str:
    return _TEXT.get(code, _TEXT["cli_unknown"])[lang == "zh"]


# Check specific causes before generic transport or configuration errors.
_REASONS = (
    ("cli_locked", r"already has an active writer|thread-store conflict|thread is already in use"),
    ("cli_credits", r"workspace is out of credits|workspace has run out of credits"),
    ("cli_provider", r"modelprovidernotconfigured|which is no longer configured|"
                     r"model provider [^\n]{0,128}(?:not found|not configured)"),
    ("cli_untrusted", r"not inside a trusted directory|not a trusted project|untrusted directory"),
    ("cli_session", r"no saved session found|no rollout found|threadnotfound|"
                    r"(?:thread|session) (?:[^\n]{1,72} )?not found"),
    ("cli_model", r"model_not_found|unsupported_model|model [^\n]{0,96}"
                  r"(?:not supported|not available|does not exist|not found)|"
                  r"(?:does not have|do not have) access to (?:the )?model"),
    ("cli_quota", r"usage[ _-]?limit|insufficient_quota|quota exceeded|rate[ _-]?limit|429 too many requests|status 429\b"),
    ("cli_auth", r"401 unauthorized|status 401\b|invalid_api_key|token_expired|refresh_token_reused|"
                 r"(?:refresh|access) token|not logged in|please (?:log|sign) in|authentication failed"),
    ("cli_permission", r"403 forbidden|status 403\b|permission denied|access (?:is )?denied|read-only file system"),
    ("cli_config", r"error (?:loading|parsing) config|failed to (?:load|parse) config|"
                   r"toml parse error|unexpected argument|unknown field"),
    ("cli_network", r"stream disconnected|error sending request|connection (?:refused|reset)|"
                    r"timed out|dns error|network is unreachable|failed to connect|status 50[0234]\b"),
)

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_ERROR = re.compile(r"^(?:error\b|thread/resume failed:|\d{4}-\d\d-\d\dT\S+\s+error\b)")


def classify_error(stderr: str) -> str:
    """Use the final diagnostic only. Codex also echoes prompts and tool output."""
    lines = _ANSI.sub("", (stderr or "")[-16384:]).lower().splitlines()
    tail = []
    for raw in reversed(lines):
        line = raw.strip()
        if not line or line.startswith(("warn:", "warning:")):
            continue
        if line in ("user", "exec", "codex", "thinking", "tokens used"):
            # Unmarked lines inside transcript sections may be prompt text.
            return "cli_unknown"
        tail.append(line)
        if _ERROR.match(line):
            break
    else:
        # Startup checks such as the Git directory check can have no prefix.
        tail = tail[:1]
    diagnostic = "\n".join(reversed(tail))
    for code, pattern in _REASONS:
        if re.search(pattern, diagnostic):
            return code
    return "cli_unknown"
