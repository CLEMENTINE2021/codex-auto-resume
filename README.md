# Codex Auto Resume GUI · Windows / macOS / Linux

[中文使用指南](#设置一条续聊任务) · [English guide](README.en.md) · [下载 / Download](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest)

**Codex 自动续聊**可以在额度重置后，自动向指定的 Codex 会话发送“继续”或自定义消息。你也可以设置倒计时或指定发送时间。界面默认跟随系统语言，右上角可切换中文和英文。

**Codex Auto Resume** sends “Continue” or a custom message to a Codex session when your quota resets. You can also set a countdown or pick a local time. The app detects your system language, and you can switch between English and Chinese in the top-right corner.

### [v1.4.0 · 更快启动与队列优化 / Faster startup and queue updates](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/tag/v1.4.0)

所有等待和重试任务共用一个计时线程。队列只更新可见行中有变化的内容，多个任务指向同一会话时，每轮只检查一次会话占用状态。

Waiting tasks and retries share one timer thread. The queue updates only the visible fields that change and checks each visible session lock once per refresh.

### 下载最新版 / Download the latest release

| 系统 / System | 解压版 / Extract once | 单文件 / Single file |
| --- | --- | --- |
| **Windows** | [x64 ZIP](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-x64.zip) · [ARM64 ZIP](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-arm64.zip) | [x64 EXE](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-x64.exe) · [ARM64 EXE](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-arm64.exe) |
| **macOS** | [Apple silicon](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-macos-arm64.zip) · [Intel](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-macos-x64.zip) | — |
| **Linux** | [x86_64 TAR.GZ](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-linux-x64.tar.gz) | [x86_64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume) |

**经常使用建议选解压版**。完整解压一次，以后直接打开文件夹中的程序。Windows 运行 EXE，macOS 打开应用，Linux 运行 `./codex-auto-resume-linux-x64/codex-auto-resume`。请保留同目录的 `_internal` 文件夹。

需要携带单个文件时可选单文件版。Linux 首次运行前执行 `chmod +x codex-auto-resume`。

**For frequent use, choose the archive.** Extract the entire folder once. Start the EXE on Windows, open the app on macOS, or run `./codex-auto-resume-linux-x64/codex-auto-resume` on Linux. Keep the adjacent `_internal` folder in place.

For a single portable download, choose the standalone EXE or Linux binary. On Linux, run `chmod +x codex-auto-resume` before the first launch.

三个平台均提供独立可执行程序，无需另装 Python。发送消息前请安装并登录 Codex CLI，确保程序能在 `PATH` 中找到 `codex`。

The desktop builds include Python. To send messages, sign in to the Codex CLI and make sure `codex` is on your `PATH`.

---

## 设置一条续聊任务

![中文版任务队列示例](docs/main-zh.png)

队列按发送时间排列，已结束的任务排在最后。大号数字显示剩余时间，最后一分钟变为橙色。会话名下方是消息预览。

1. 点击**添加任务**（Ctrl+N），选择账号和会话。可按标题、目录或会话 ID 搜索。
2. 设置**发送时间**，填写**发送内容**。默认等额度重置后再发送“继续”。
3. 核对会话和消息。定时任务点击**加入队列**。如果选择了**立即发送**，点击**确认发送**。
4. 要修改任务，右键选择**编辑任务**，也可以双击或选中后按 **F2** 或 **Enter**。

![添加任务示例](docs/add-zh.png)

编辑时会暂停该任务的发送，并显示原定发送时刻。只改消息不会重启倒计时。保存后沿用原任务编号，取消编辑会恢复原计划。如果原定时间已过，程序会先询问是否立即发送原消息。

正在发送的任务暂时不能编辑。已结束的任务可以修改后**重新排队**。新建任务时设置的重试次数、间隔和检测范围会作为下次添加的默认值。编辑已有任务只影响该任务。

### 队列操作

| 操作 | 用法 |
| --- | --- |
| 复制任务 | 右键选择**复制任务**，或按 Ctrl+D（Mac 上用 ⌘D）。副本会带入原会话、时间、消息和设置，确认后分配新编号。原任务照常执行。 |
| 复制发送内容 | 将完整消息复制到剪贴板，不创建任务。 |
| 取消任务 | 通过右键、工具栏或 Delete 键取消等待或重试中的任务。取消后立即移除，不保留队列记录。 |
| 移出队列 | 右键已完成或失败的任务可单独移除。有两条以上已结束记录时，菜单还会显示**清理全部已结束任务**和数量。 |
| 调整列宽 | 拖动表头分隔线。程序退出时保存列宽比例，双击任意分隔线可恢复默认列宽。 |

点菜单外的任意位置或按 Esc 即可收起右键菜单。

**请保持程序运行、电脑唤醒。关闭程序会取消等待中的任务。** 账号选择用于匹配额度信息，实际发送使用 Codex CLI 当前登录的账号。

| 发送方式 | 用法 |
| --- | --- |
| 额度重置后 | 选择会话后检测重置时间，默认额外等待 30 秒。如果时间已过或没有检测到，请重新检测，或改用其他方式。 |
| 倒计时 | 从加入队列开始计时，可一键选 1 分钟或 5 小时，也可以调节时、分、秒。 |
| 指定时间 | 选择今天、明天或其他日期，按电脑本地时间发送。日期也可手动输入 `YYYY-MM-DD`。 |
| 立即发送 | 无需设置日期或倒计时。点击**确认发送**后执行。 |

## 核心功能

- **睡眠值守 · 自动续跑**：读取 `rate_limits` 中的 `resets_at` 时间戳，自动加上缓冲秒数（默认 30s），到点自动调用 `codex exec resume` 续发提示词。
- **多任务队列与实时倒计时**：支持同时排期多个会话，1 秒级刷新倒计时、任务状态和会话锁状态；支持立即发送、取消选中任务、清理已完成任务。
- **精准会话检测**：支持「仅检测选中会话的重置时间」，避免多账号同 `plan_type` 下 `rate_limits` 串台。
- **过期时间预警 & 快捷按钮**：重置时间已过时会标红并暂停排队。倒计时提供「1 分钟」「5 小时」快捷按钮。
- **线程占用检测与防冲突提醒**：跨平台检测 `~/.codex/thread-writer-locks/<thread_id>.lock`（Windows 使用 `msvcrt.locking`，Linux/macOS 使用 `fcntl.flock`），实时显示 `空闲` / `占用中`；如果会话正在桌面端打开，避免盲目重发导致 `thread-store conflict`。
- **自动重试**：可配置缓冲秒数、最大重试次数（默认 1）与重试间隔（默认 20s）；遇到 `already has an active writer` 等锁冲突时跳过无效重试。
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

- Windows 程序未做代码签名，macOS 应用使用临时签名，未经 Apple 公证。首次启动时系统可能提示风险。

- **关闭桌面端对应会话窗口**：如果某个会话正在 ChatGPT/Codex 桌面端打开，会持有专属写入锁，导致 `codex exec resume` 报错 `thread-store conflict: thread <id> already has an active writer`。离开电脑前记得关掉对应会话窗口（工具内状态会显示为 `空闲`）。
- **防止电脑休眠**：确保夜间电脑不会进入深度睡眠（Windows 电源选项 / macOS `caffeinate` / Linux 电源管理）。

## 打包为独立可执行文件（可选）

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name codex-auto-resume codex_auto_resume_gui.py
```

## License

MIT License
