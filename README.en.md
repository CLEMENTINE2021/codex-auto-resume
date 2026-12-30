# Codex Auto Resume · Windows / macOS / Linux

English · [简体中文](README.md)

**Codex Auto Resume** sends “Continue” or a custom message to a Codex session when your quota resets. You can also set a countdown or pick a local time. The app detects your system language, and you can switch between English and Chinese in the top-right corner.

**[What’s new in v1.6.0](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/tag/v1.6.0)**

The queue keeps its classic dark blue selection, with monospaced countdowns and an orange highlight in the final minute. Right-click a task to edit, duplicate or cancel it. Import accounts locally or from CC Switch, run separate sessions in parallel, and choose between background sending and opening Codex CLI.

[Download the latest release](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest). The desktop builds include Python and Tk. You need a signed-in Codex CLI on your PATH to send messages.

| System | Extract once | Single file |
| --- | --- | --- |
| **Windows** | [x64 ZIP](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-x64.zip) · [ARM64 ZIP](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-arm64.zip) | [x64 EXE](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-x64.exe) · [ARM64 EXE](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-arm64.exe) |
| **macOS** | [Apple silicon](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-macos-arm64.zip) · [Intel](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-macos-x64.zip) | — |
| **Linux** | [x86_64 TAR.GZ](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-linux-x64.tar.gz) | [x86_64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume) |

**For frequent use, choose the archive.** Extract the entire folder once. Start the EXE on Windows, open the app on macOS, or run `./codex-auto-resume-linux-x64/codex-auto-resume` on Linux. Keep the adjacent `_internal` folder in place.

For a single portable download, choose the standalone EXE or Linux binary. On Linux, run `chmod +x codex-auto-resume` before the first launch.

Windows builds are unsigned. macOS builds use an ad hoc signature and have not been notarized by Apple. Your OS may show a warning on first launch.

![English task queue with example sessions](docs/main-en.png)

## Schedule a message

The queue shows the nearest deadline first, with finished tasks at the bottom. The countdown uses days, hours, minutes and seconds and turns orange in the last minute. It stays at **0 s** after the deadline and counts down again if a retry is scheduled. The line below shows the local send time, such as `14:30:00`. Open **Edit task** to check the date. Each session title appears above a preview of its message.

The **Status** column pairs each task state with a small icon. If the session is busy, a yellow triangle and **Session in use** appear below the current state. The warning clears automatically when the lock is released. The app checks the writer at dispatch.

1. Click **Add task** (Ctrl+N, or ⌘N on Mac). On the left, choose an account and search for a session by title, directory or ID.
2. On the right, choose **After reset** for a detected reset plus a buffer (30 seconds by default), **Countdown** for a delay starting when you add the task, **Date & time** for a local date and time, or **Send now** for immediate delivery.
3. Write the message and check the session. For a scheduled message, compare the local clock at the top with the send time at the bottom, then click **Add to queue**. For immediate delivery, click **Confirm send**.
4. Select a row and choose **Edit task** from the toolbar or the right-click menu. You can also double-click it or press F2 or Enter.

![Add task dialog](docs/add-en.png)

### Sending and session locks

Every task uses the selected account’s Codex CLI. ChatGPT can remain closed. Different sessions can run in parallel. Tasks for the same session run in order.

- Background delivery is the default. Select **Open Codex CLI on send** next to **Message** to launch a terminal instead. Once the status reads **In CLI**, check that terminal for replies and permission requests. Interactive handoffs are never retried.
- At the deadline, the app checks the login, session and project directory before inspecting the writer lock. It automatically stops a verified ChatGPT backend or dedicated Codex CLI holding that session. **This may interrupt other chats managed by the same ChatGPT process.** Browsing and editing tasks never triggers a shutdown.
- Tasks sharing a ChatGPT process coordinate one shutdown. Each task checks that its own lock has cleared and its login is still valid before sending. Tasks blocked by another shared service stay in line and can be cancelled. An unverified or unreleasable writer stops dispatch and displays an error.

**Before scheduling**, the app checks login expiry, session history and the working directory. For background tasks outside Git, it passes `--skip-git-repo-check` only for a directory explicitly trusted by the sender or the original shared session's configuration, or after you approve that directory for this task. Explicitly untrusted projects are blocked. The app leaves both configurations unchanged and checks the directory and trust again before sending. If the directory disappears, changes identity or loses its authorization, the task stops.

**After reset** shows the percentage remaining from a local Codex usage record. For example, 80% used appears as **20% remaining**. If the record contains only a reset time, the app shows **Remaining quota unknown** and still lets you schedule the message.

Editing pauses delivery for that task and shows its scheduled local time. Changing the message keeps the original deadline and task number. Cancelling the edit restores the original schedule. If the deadline has passed, the app asks before sending the original message.

Tasks currently sending cannot be edited. Edit a finished task and choose **Requeue** to schedule it again.

**Keep the app open and the computer awake.** Closing the app cancels pending tasks.

If reset information is missing or expired, check again or choose a different scheduling mode. The **Settings** section in **Add task** sets the detection scope and retry defaults for future tasks. When editing an existing task, these changes apply to that task only.

## Parallel accounts and sessions

You can keep three or more valid logins. Different sessions can run at the same time. For example, schedule two sessions on account A and one on account B at the same time. Each starts independently. Tasks for the same session in the same [Codex home](https://developers.openai.com/codex/config-advanced/) take turns. Exit an interactive session when finished so it can release its lock.

**Each account appears once.** The picker groups logins by email address (case-insensitive) and workspace. If an email belongs to multiple workspaces, the picker shows the last few characters of each workspace ID.

**Find recent desktop sessions.** In **Add task**, choose the sending account and select **Local recents**. Click **Refresh** after continuing a conversation on the desktop. Search by desktop name, original title, folder or session ID.

- **Local recents** is the default. It combines the selected account’s sessions with recent sessions available in the default Codex home, sorted by last activity. The desktop index records the creator, but lacks a complete list of accounts that have used each session. You may see conversations that you have never opened with the selected account.
- **This account** shows the account’s own folders and sessions it created in the default Codex home. Other accounts’ private folders stay separate.

Check the account and session before scheduling. Cross-account resume uses the selected account for the original conversation context and writes replies back to the same session. You can leave CC Switch on another account. Quota checks skip the cross-account session to avoid using another account’s quota. If the reset time is unavailable, choose a countdown, a date and time, or immediate delivery.

The app reads local history only. It does not download conversations from the cloud or other devices. Cross-account resume requires a login with a known user and workspace, a local index with creator fields, and a readable session file. If your sessions are elsewhere, link the original Codex home through **Accounts**.

**Model providers for shared sessions.** When a session uses a provider such as `custom` that the sending account lacks, both background and terminal launches can use the matching ChatGPT provider definition from the default `config.toml` for that command only. The sending account’s own settings take precedence. Configure providers with custom endpoints, credentials or headers separately for that account. If a background task shows **No provider**, check the sending account’s `config.toml` before requeuing.

Only usable local logins appear. If a selected login becomes unavailable, the app clears the selection and keeps the draft and sessions. Choose **Accounts → Import from CC Switch** or **Import from this computer** to restore it.

**Auto-sync CC Switch accounts**

Choose **Add task → Accounts → Auto-sync CC Switch accounts**. The app links each managed Codex account with a usable local login. If a new account is missing, leave Auto Resume running and switch to that account once in CC Switch. Once it appears in the account list, you can switch back.

- Each account has a separate `CODEX_HOME`. Each task starts its own Codex CLI process using the selected login. One CLI installation is enough.
- Auto Resume checks local logins at startup, when login files change and when you click **Refresh**. It checks the selected account again before sending or retrying. When a newer login is available, it updates the local copy. If the login expires without an update, select that account in CC Switch again or sign in again.
- Turning off sync keeps linked folders. Unlinking a folder excludes it from future syncs until you import it manually.

**Import selected accounts from CC Switch manually**

1. Choose **Add task → Accounts → Import from CC Switch**. Check the accounts you want or click **Select all**. Review expiry times and click **Import selected**. Green **Ready to use** accounts are already saved. Choose **Update available** to extend a saved login.
2. For a gray **No usable login** row, first save the available accounts you want. Switch to the gray account in CC Switch, click **Refresh** here and import it. Earlier saved logins remain available until they expire. If a row stays gray, sign in again in CC Switch.
3. Select the account by email. Choose an existing session or click **Accounts → Start a session in a project**. Choose a project, start chatting, exit the CLI and refresh the list.
4. Schedule a task for each session. Background and interactive sends use the selected login. If the login becomes unavailable or session ownership changes before dispatch, the task stops and shows **Check login**.

![CC Switch account picker](docs/switch-en.png)

The app reads the managed Codex accounts and [locally saved logins](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/en/1-getting-started/1.5-settings.md) in the [default CC Switch folder](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/en/5-faq/5.1-config-files.md) and checks both the current Codex login and the linked login folders. It also checks Codex login records in the CC Switch database in read-only mode. Both user and workspace must match. Auto-sync is off by default. Manual imports save only the accounts you select. CC Switch files and the active login stay unchanged.

To import only the current login from `CODEX_HOME/auth.json`, choose **Accounts → Import from this computer**. Automatic and manual imports save temporary credentials without copying refresh tokens, API keys or chat history. With auto-sync off, refresh the login in Codex or CC Switch and import it again before it expires. Reimporting keeps sessions for that account. Keychain-only logins, API keys and logins without a readable expiry cannot be imported.

![Accounts menu](docs/accounts-en.png)

For ongoing use, choose **Accounts → Sign in to another account**, complete the CLI login and click **Refresh**. If you already have a separate signed-in Codex home, choose **Link existing Codex folder** and select the folder containing `auth.json`. New and imported homes live in `auto-resume-accounts/` under the default `CODEX_HOME`. Unlinking a folder keeps its login and session files. Keep these directories private.

## Queue controls

- **Duplicate task** on the toolbar or right-click menu opens a prefilled form. You can also press Ctrl+D or ⌘D on Mac. The original keeps running. Confirm to create a separate task with a new number.
- **Copy message** (Ctrl+C, or ⌘C on Mac) copies the full message from the selected task even if its preview is cut short. The status bar briefly confirms the task number.
- **Cancel task** (Delete) stops a waiting or retrying task and removes it immediately.
- Right-click a finished task and choose **Remove from queue** to remove that entry. With two or more finished tasks, the menu also shows **Clear all finished tasks** and the count. Removing an entry leaves its terminal open.
- Click outside the menu or press Esc to close it. Drag the dividers between headers to resize columns. Widths are remembered on exit. Double-click any divider to reset all widths.

Click **View error** in a failed row to see the reason. Removing the row or closing the app clears this information.

## Language

**Auto** uses Chinese on Chinese-language systems and English elsewhere. Select **中文** or **English** to override it. Switching preserves custom text and queued messages. Preferences are saved to `~/.codex/auto_resume_config.json` on exit.

## Run from source

Use Python 3.10+ with Tkinter. Python 3.11 and later include all required modules. On Python 3.10, install `tomli` to enable automatic provider configuration for shared sessions.

```bash
python3 codex_auto_resume_gui.py
python3 -m unittest discover -s tests -v
```

For headless GUI tests on Linux, prefix the test command with `xvfb-run -a`.

MIT License
