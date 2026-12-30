# Codex Auto Resume GUI · Windows / macOS / Linux

[中文使用指南](#设置一条续聊任务) · [English guide](README.en.md) · [下载 / Download](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest)

**Codex 自动续聊**可以在额度重置后，自动向指定的 Codex 会话发送“继续”或自定义消息。你也可以设置倒计时或指定发送时间。界面默认跟随系统语言，右上角可切换中文和英文。

**Codex Auto Resume** sends “Continue” or a custom message to a Codex session when your quota resets. You can also set a countdown or pick a local time. The app detects your system language, and you can switch between English and Chinese in the top-right corner.

### [v1.6.0 · 多账号并行与经典队列 / Parallel accounts and classic queue](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/tag/v1.6.0)

任务队列保留深蓝色整行选中效果，用等宽数字显示剩余时间，最后一分钟用橙色提醒。右键可编辑、复制或取消任务。支持从本机或 CC Switch 导入账号，不同会话可以并行发送。可选择后台发送，或在发送时打开 Codex CLI。

The queue keeps its classic dark blue selection, with monospaced countdowns and an orange highlight in the final minute. Right-click a task to edit, duplicate or cancel it. Import accounts locally or from CC Switch, run separate sessions in parallel, and choose between background sending and opening Codex CLI.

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

队列按发送时间排列，已结束的任务排在最后。时间列上行按天、时、分、秒倒计时，最后一分钟变为橙色。计时结束后保留 **0 秒**，等待重试时重新倒计时。下行只显示本地发送时刻，例如 `14:30:00`。跨天任务可在编辑窗口核对日期。会话名下方是消息预览。

**状态**列用图标和短文字标示任务进度。沙漏表示等待，信封表示发送，回转箭头表示等待重试，铅笔表示编辑，绿勾和红叉分别表示完成和失败。会话被占用时，同一格下方会出现黄色警告三角和“会话被占用”。解除占用后，警告自动消失。到点后程序会自动处理占用。

1. 点击**添加任务**（Ctrl+N，Mac 上用 ⌘N），在左侧选择账号和会话。可按标题、目录或会话 ID 搜索。
2. 在右侧设置**发送时间**，填写**发送内容**。默认等额度重置后再发送“继续”。
3. 对照右上角的本地时间和底部的预计发送时间，核对会话和消息。定时任务点击**加入队列**。如果选择了**立即发送**，点击**确认发送**。
4. 选中任务后，从工具栏或右键菜单选择**编辑任务**。也可以双击任务，或按 **F2** 或 **Enter**。

![添加任务示例](docs/add-zh.png)

### 发送与会话占用

任务使用所选账号的独立 Codex CLI。无需打开 ChatGPT 或提前加载会话。不同会话可以同时发送，同一会话内的任务依次执行。

- 默认在后台发送。勾选「发送内容」旁的**发送时打开 Codex CLI**，到点会打开终端。出现「已转交 CLI」后，请在终端查看回复和处理权限确认。交互模式不会自动重发。
- 到点后，程序先检查账号、会话和项目目录，再检查写入锁。如果锁由 ChatGPT 的 Codex 后台进程或独占会话的 CLI 持有，程序会自动结束该进程。**同一 ChatGPT 进程管理的其他会话也可能中断。** 编辑、浏览任务不会触发此操作。
- 几条任务共用一个占用进程时，程序只请求关闭一次。各任务在确认自己的会话已释放、登录仍有效后继续发送。其他共享服务占用时会显示「等待会话」，可取消。无法确认占用方或解除占用时，任务停止并显示原因。

**排队前检查。** 程序会核对登录有效期、会话记录和项目目录。后台续聊非 Git 目录时，若发送账号或共享会话的原始配置明确标记该目录为可信，程序会仅为本次命令传入 `--skip-git-repo-check`。没有信任记录时，在排队前确认一次。明确标为不信任的项目会停止排队。程序不会改写账号配置，发送前还会复查目录与信任状态。若目录消失、被替换或授权撤销，任务会停止。

「额度重置后」根据本地 Codex 记录显示剩余百分比。例如，记录中已用 80% 时，界面显示「剩余 20%」。如果记录只有重置时间，界面会提示「剩余额度未知」，仍然可以按重置时间排队。

编辑时会暂停该任务的发送，并显示原定发送时刻。只改消息不会重启倒计时。保存后沿用原任务编号，取消编辑会恢复原计划。如果原定时间已过，程序会先询问是否立即发送原消息。

正在发送的任务暂时不能编辑。已结束的任务可以修改后**重新排队**。新建任务时设置的重试次数、间隔和检测范围会作为下次添加的默认值。编辑已有任务只影响该任务。

### 队列操作

![任务右键菜单](docs/queue-menu-zh.png)

| 操作 | 用法 |
| --- | --- |
| 复制任务 | 从工具栏或右键菜单选择**复制任务**，或按 Ctrl+D（Mac 上用 ⌘D）。副本会带入原会话、时间、消息和设置，确认后分配新编号。原任务照常执行。 |
| 复制发送内容 | 选中任务后按 Ctrl+C（Mac 上用 ⌘C），或右键选择**复制发送内容**。即使预览被截短，也会复制完整消息，底栏会短暂显示任务编号。 |
| 取消任务 | 通过右键、工具栏或 Delete 键取消等待或重试中的任务。取消后立即移除，不保留队列记录。 |
| 移出队列 | 右键已结束的任务可单独移除。有两条以上已结束记录时，菜单还会显示**清理全部已结束任务**和数量。移除已转交的任务不会关闭终端。 |
| 调整列宽 | 拖动表头分隔线。程序退出时保存列宽比例，双击任意分隔线可恢复默认列宽。 |

点菜单外的任意位置或按 Esc 即可收起右键菜单。

**请保持程序运行、电脑唤醒。关闭程序会取消等待中的任务。**

任务失败时，点击状态列的**查看原因**。移出任务或退出程序后，失败信息随之清除。

### 多账号和多会话并行

软件可保留三个及以上账号的有效登录。同一账号下的不同会话可以同时发送。多个账号各自使用独立的 [Codex 工作目录 `CODEX_HOME`](https://developers.openai.com/codex/config-advanced/) 时也可并行。例如，给账号 A 的两个会话和账号 B 的一个会话设同一个时间，三条任务会各自启动。发往同一目录、同一会话的任务会依次启动，等待中的任务可取消。交互终端可能会持续占用会话，用完请退出。

**同一个账号只显示一次。** 程序按邮箱和工作区识别账号，忽略邮箱大小写。同一邮箱有多个工作区时，账号名旁会显示工作区编号的末几位。

**找回桌面端最近用过的会话。** 在**添加任务**中选好发送账号，点**本机最近**。在桌面端续聊后，点**刷新**即可更新列表。可以按桌面端名称、原始标题、目录或会话 ID 搜索。

- **本机最近**默认显示所选账号的会话和本机默认 Codex 目录中最近的可用会话，按最近活动时间排列。桌面端索引记录了创建账号，无法完整识别每次续聊的账号，因此也会列出其他账号创建、你还没用这个账号打开过的会话。
- **仅此账号**显示所选账号的独立目录和默认目录中由该账号创建的会话。其他账号的独立目录始终分开。

跨账号续聊直接使用选定账号发送原会话的上下文，并将回复写回原会话。加入队列前请核对账号和会话。无需切换 CC Switch。跨账号续聊时，额度检测会跳过该会话，避免把其他账号的额度当作所选账号的额度。若无法确认重置时间，请改用倒计时、指定时间或立即发送。

程序只读取本机记录，不从云端或其他设备下载聊天。跨账号续聊需要可识别用户和工作区的登录、包含创建账号字段的本地索引和可读的会话文件。若记录保存在其他目录，可通过**账号 → 关联已有 Codex 目录**添加原目录。

**跨账号续聊的模型服务。** 若原会话使用 `custom` 等服务，而发送账号缺少该定义，后台发送和打开 CLI 都会尝试从默认 `config.toml` 读取对应的 ChatGPT 服务定义，仅对本次命令生效。发送账号已有的配置优先。包含自定义地址、密钥或请求头的服务需要在发送账号中单独配置。后台任务若显示**缺少服务配置**，请检查该账号的 `config.toml` 后再重新排队。

下拉框只显示本机登录可用的账号。若选中会话的登录失效，程序会清空选择并暂停提交，保留草稿和原会话。通过**账号 → 从 CC Switch 导入**或**从本机导入**更新后即可再次选择。

**自动同步 CC Switch 账号**

在**添加任务 → 账号**里勾选**自动同步 CC Switch 账号**。程序会为 CC Switch 中已有有效登录的 Codex 账号建立独立目录。新账号没出现时，保持本程序运行，在原版 CC Switch 里切到该账号一次。等它出现在账号列表里，就可以切回。无需逐个点击导入。

- 每个账号有自己的 `CODEX_HOME`。任务到点时各自启动一个 Codex CLI 进程，使用已选账号，只需安装一份 CLI。
- 程序在启动时、登录文件变化后和手动刷新时检查本机登录。发送和重试前，它还会单独复查该任务的账号。有更新的有效登录时会自动保存。登录过期且找不到可用更新时，请在 CC Switch 切回该账号或重新登录。
- 关掉自动同步会保留已关联的目录。解除关联后，程序会跳过该目录，手动导入即可恢复。

**手动从 CC Switch 批量导入**

1. 打开**添加任务 → 账号 → 从 CC Switch 导入**。勾选需要的账号，或点**全选可导入项**，核对到期时间后点**导入所选账号**。绿色的**已可用**无需重复添加。出现**可更新**时，可以延长已有登录的有效期。
2. 如果有灰色的**未找到有效登录**，请先把当前可导入的账号保存好。然后在 CC Switch 切换到灰色账号，回到导入窗口点**刷新**，勾选并导入。切换后程序仍会识别此前已保存且有效的登录。若仍是灰色，请在 CC Switch 中重新登录该账号。
3. 在添加任务窗口按邮箱选择账号。可直接选择已有会话，或点**账号 → 为此账号新建会话**，选择项目，在 CLI 中开始对话，退出后刷新。
4. 分别为各会话添加任务。后台发送和交互终端都会使用所选账号。若发送前发现登录已失效或会话归属发生变化，任务会停止并显示**账号异常**。

![CC Switch 批量导入示例](docs/switch-zh.png)

程序读取 [CC Switch 默认目录](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/en/5-faq/5.1-config-files.md)里的 Codex 账号列表和[本机暂存登录](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/en/1-getting-started/1.5-settings.md)，同时检查当前 Codex 登录和本软件已关联的登录目录。程序还会只读检查 CC Switch 数据库里的 Codex 登录。用户和工作区均匹配才会保存。自动同步默认关闭，手动导入时只保存勾选的账号。程序不会改写 CC Switch 或切换当前账号。

**只导入当前登录**可选**账号 → 从本机导入**，读取当前 `CODEX_HOME/auth.json`。自动同步和手动导入都只保存临时凭据，不复制刷新令牌、API 密钥或聊天记录。未开启自动同步时，可在 Codex 或 CC Switch 更新登录后再次导入同一账号。已有的独立会话会保留。仅存于系统钥匙串的登录、无法识别到期时间的登录和 API 密钥无法导入。

![账号菜单](docs/accounts-zh.png)

**长期使用**可选**账号 → 登录新账号**，完成 Codex CLI 登录后点**刷新**。如果已有独立的登录目录，点**关联已有 Codex 目录**，选择包含 `auth.json` 的文件夹。新建和导入的登录目录位于默认 `CODEX_HOME` 下的 `auto-resume-accounts/`，解除关联会保留登录文件和会话。请妥善保管这些目录。

### 发送方式

| 发送方式 | 用法 |
| --- | --- |
| 额度重置后 | 选择会话后检测重置时间，默认额外等待 30 秒。如果时间已过或没有检测到，请重新检测，或改用其他方式。 |
| 倒计时 | 从加入队列开始计时，可一键选 1 分钟或 5 小时，也可以调节时、分、秒。 |
| 指定时间 | 选择今天、明天或其他日期，按电脑本地时间发送。日期也可手动输入 `YYYY-MM-DD`。 |
| 立即发送 | 无需设置日期或倒计时。点击**确认发送**后执行。 |

## 核心功能

- **额度重置后自动续聊**。读取 `rate_limits` 中的 `resets_at` 时间戳，加上缓冲秒数（默认 30 秒），到点默认调用 `codex exec resume` 在后台发送消息。
- **多任务队列与实时倒计时**支持同时排期多个会话，每秒刷新倒计时、任务状态和占用警告。可立即发送、取消选中任务或清理已完成任务。
- **精准会话检测**。勾选「仅检测选中会话的重置时间」后，不会回查同目录中的其他会话。
- **过期时间预警 & 快捷按钮**：重置时间已过时会标红并暂停排队。倒计时提供「1 分钟」「5 小时」快捷按钮。
- **会话占用检测**通过 `~/.codex/thread-writer-locks/<thread_id>.lock` 判断写入锁状态（Windows 使用 `msvcrt.locking`，Linux/macOS 使用 `fcntl.flock`）。添加任务时可以查看会话是否空闲，队列只在占用时提醒。
- **自动重试**：可配置缓冲秒数、最大重试次数（默认 1）与重试间隔（默认 20s）；遇到 `already has an active writer` 等锁冲突时跳过无效重试。
- **实时搜索过滤**：按标题、会话 ID、`cwd` 快速检索最近 150 个非归档会话（只读模式访问 SQLite，不干扰 Codex 正常写入）。
- **支持 Windows、Linux 和 macOS**。可以直接使用当前 Codex 登录。需要多账号时可开启 CC Switch 自动同步，或手动选择要导入的账号。
- **一键安装 Codex CLI & Node.js/npm**：启动自动检测是否安装 `codex` CLI，未安装时提供一键安装按钮，自动识别包管理器（`winget` / `brew` / `pacman -Syu` / `apt-get` / `dnf`）并在需要时自动请求管理员权限（UAC / `osascript` / `pkexec`）。
- **桌面通知 & 配置持久化**：任务完成或失败时发送系统桌面通知（`notify-send` / `osascript` / PowerShell Toast）；关闭窗口自动保存配置到 `~/.codex/auto_resume_config.json`。

---

## 从源码运行（可选）

- Python 3.10+（需包含 `tkinter`）
- `codex` CLI（若未安装，可在 GUI 内点击一键安装）
- Python 3.11 及以上无需第三方 Python 依赖。使用 Python 3.10 时，自动补充模型服务配置需要安装 `tomli`。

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

- 任务到点时可能结束占用会话的 ChatGPT 后台进程。请提前保存该进程下其他会话的工作。
- **防止电脑休眠**：确保夜间电脑不会进入深度睡眠（Windows 电源选项 / macOS `caffeinate` / Linux 电源管理）。

## 打包为独立可执行文件（可选）

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name codex-auto-resume codex_auto_resume_gui.py
```

## License

MIT License
