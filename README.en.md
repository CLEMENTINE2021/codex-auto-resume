# Codex Auto Resume · Windows / macOS / Linux

English · [简体中文](README.md)

**Codex Auto Resume** sends “Continue” or a custom message to a Codex session when your quota resets. You can also set a countdown or pick a local time. The app detects your system language, and you can switch between English and Chinese in the top-right corner.

**[What’s new in v1.5.0](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/tag/v1.5.0)**

The classic desktop interface pairs beveled controls with a compact task list. The queue shows the countdown above the local send time and highlights the last minute in orange. Select a task to edit, duplicate or cancel it from the toolbar. In the task editor, choose a session on the left and set the time, message and retries on the right.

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

The **Status** column pairs each task state with a small icon. If the session is busy, a yellow triangle and **Session in use** appear below the current state. The warning clears automatically when the lock is released. It does not pause scheduled sends. Close the matching session in the desktop app before the send time to avoid a write conflict.

1. Click **Add task** (Ctrl+N, or ⌘N on Mac). On the left, choose an account and search for a session by title, directory or ID.
2. On the right, choose **After reset** for a detected reset plus a buffer (30 seconds by default), **Countdown** for a delay starting when you add the task, **Date & time** for a local date and time, or **Send now** for immediate delivery.
3. Write the message and check the session. For a scheduled message, compare the local clock at the top with the send time at the bottom, then click **Add to queue**. For immediate delivery, click **Confirm send**.
4. Select a row and choose **Edit task** from the toolbar or the right-click menu. You can also double-click it or press F2 or Enter.

![Add task dialog](docs/add-en.png)

**After reset** shows the percentage remaining from a local Codex usage record. For example, 80% used appears as **20% remaining**. If the record contains only a reset time, the app shows **Remaining quota unknown** and still lets you schedule the message.

Editing pauses delivery for that task and shows its scheduled local time. Changing the message keeps the original deadline and task number. Cancelling the edit restores the original schedule. If the deadline has passed, the app asks before sending the original message.

Tasks currently sending cannot be edited. Edit a finished task and choose **Requeue** to schedule it again.

**Keep the app open and the computer awake.** Closing the app cancels pending tasks. The CLI sends as the currently signed-in user. Choosing an account helps match reset data, but does not switch CLI accounts. Close the matching session in the desktop client to avoid a write conflict.

If reset information is missing or expired, check again or choose a different scheduling mode. The **Settings** section in **Add task** sets the detection scope and retry defaults for future tasks. When editing an existing task, these changes apply to that task only.

## Queue controls

- **Duplicate task** on the toolbar or right-click menu opens a prefilled form. You can also press Ctrl+D or ⌘D on Mac. The original keeps running. Confirm to create a separate task with a new number.
- **Copy message** (Ctrl+C, or ⌘C on Mac) copies the full message from the selected task even if its preview is cut short. The status bar briefly confirms the task number.
- **Cancel task** (Delete) stops a waiting or retrying task and removes it immediately.
- Right-click a completed or failed task and choose **Remove from queue** to remove that entry. With two or more finished tasks, the menu also shows **Clear all finished tasks** and the count.
- Click outside the menu or press Esc to close it. Drag the dividers between headers to resize columns. Widths are remembered on exit. Double-click any divider to reset all widths.

## Language

**Auto** uses Chinese on Chinese-language systems and English elsewhere. Select **中文** or **English** to override it. Switching preserves custom text and queued messages. Preferences are saved to `~/.codex/auto_resume_config.json` on exit.

## Run from source

Use Python 3.10+ with Tkinter. The app uses only the Python standard library.

```bash
python3 codex_auto_resume_gui.py
python3 -m unittest discover -s tests -v
```

For headless GUI tests on Linux, prefix the test command with `xvfb-run -a`.

MIT License
