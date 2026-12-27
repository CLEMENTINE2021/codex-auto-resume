# Codex Auto Resume GUI · Windows / macOS / Linux

**Windows、macOS、Linux 三大桌面平台均提供独立可执行程序，无需另装 Python。**

tibo发两次连续重置，中间只隔1天时间，烦恼额度用不完？用这个工具在你睡觉的时候给codex发“继续”

**Codex Auto Resume GUI** 是一个跨平台桌面工具：自动读取你账号的额度重置时间（`resets_at`），**在额度重置的时候自动续给 Codex 会话发消息**

| 系统 | 下载 v1.0.0 | 启动方式 |
| --- | --- | --- |
| **Windows** | [Intel / AMD x64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/download/v1.0.0/codex-auto-resume-windows-x64.exe) · [ARM64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/download/v1.0.0/codex-auto-resume-windows-arm64.exe) | 双击 `.exe` |
| **macOS** | [Apple 芯片](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/download/v1.0.0/codex-auto-resume-macos-arm64.zip) · [Intel 芯片](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/download/v1.0.0/codex-auto-resume-macos-x64.zip) | 解压 ZIP，打开 `codex-auto-resume.app` |
| **Linux** | [x86_64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/download/v1.0.0/codex-auto-resume) | 在下载目录运行 `chmod +x codex-auto-resume && ./codex-auto-resume` |

自动续聊需要安装并登录 Codex CLI。请确保程序能在 `PATH` 中找到 `codex`。

[查看最新版本和启动说明](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest)

---
<img width="802" height="1030" alt="Screenshot_2026-12-27_02-43-44" src="https://github.com/user-attachments/assets/abaefde7-9c11-49e8-9367-3e6a7a8dde2c" />

## 核心功能

- **睡眠值守 · 自动续跑**：读取 `rate_limits` 中的 `resets_at` 时间戳，自动加上缓冲秒数（默认 30s），到点自动调用 `codex exec resume` 续发提示词。
- **多任务队列与实时倒计时**：支持同时排期多个会话，1 秒级刷新倒计时、任务状态和会话锁状态；支持立即发送（测试）、取消选中任务、清理已完成任务。
- **精准会话检测**：支持「仅从选中会话检测刷新时间」，避免多账号同 `plan_type` 下 `rate_limits` 串台。
- **过期时间预警 & 快捷按钮**：若检测到 `resets_at` 已过期，界面会标红提醒，并提供「设为 +1 分钟」「设为 +5 小时」快捷按钮。
- **线程占用检测与防冲突提醒**：跨平台检测 `~/.codex/thread-writer-locks/<thread_id>.lock`（Windows 使用 `msvcrt.locking`，Linux/macOS 使用 `fcntl.flock`），实时显示 `空闲` / `占用中`；如果会话正在桌面端打开，避免盲目重发导致 `thread-store conflict`。
- **自动重试 & 输出回显**：可配置缓冲秒数、最大重试次数（默认 1）与重试间隔（默认 20s）；日志记录 `stdout` 末尾 4 行与 `stderr` 摘要；遇到 `already has an active writer` 等锁冲突时跳过无效重试。
- **实时搜索过滤**：按标题、会话 ID、`cwd` 快速检索最近 150 个非归档会话（只读模式访问 SQLite，不干扰 Codex 正常写入）。
- **跨平台 & 无 `cc-switch` 也能用**：支持 Windows / Linux / macOS；优先读取 `~/.cc-switch/codex_oauth_auth.json`，不存在时自动回退到 `~/.codex/auth.json`。
- **一键安装 Codex CLI & Node.js/npm**：启动自动检测是否安装 `codex` CLI，未安装时提供一键安装按钮，自动识别包管理器（`winget` / `brew` / `pacman -Syu` / `apt-get` / `dnf`）并在需要时自动请求管理员权限（UAC / `osascript` / `pkexec`）。
- **桌面通知 & 配置持久化**：任务完成或失败时发送系统桌面通知（`notify-send` / `osascript` / PowerShell Toast）；关闭窗口自动保存配置到 `~/.codex/auto_resume_config.json`。

---

## 从源码运行（可选）

- Python 3.10+（需包含 `tkinter`）
- `codex` CLI（若未安装，可在 GUI 内点击一键安装）
- 无第三方 Python 依赖，开箱即用

```bash
git clone https://github.com/CLEMENTINE2021/codex-auto-resume.git
cd codex-auto-resume
python3 codex_auto_resume_gui.py
```

Windows 用户直接双击或在终端运行：

```powershell
python codex_auto_resume_gui.py
```

## 使用提醒

- **关闭桌面端对应会话窗口**：如果某个会话正在 ChatGPT/Codex 桌面端打开，会持有专属写入锁，导致 `codex exec resume` 报错 `thread-store conflict: thread <id> already has an active writer`。离开电脑前记得关掉对应会话窗口（工具内状态会显示为 `空闲`）。
- **防止电脑休眠**：确保夜间电脑不会进入深度睡眠（Windows 电源选项 / macOS `caffeinate` / Linux 电源管理）。

## 打包为独立可执行文件（可选）

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name codex-auto-resume codex_auto_resume_gui.py
```

## License

MIT License
