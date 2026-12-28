# Codex Auto Resume · Windows / macOS / Linux

English · [简体中文](README.md)

**Codex Auto Resume** sends “Continue” or a custom message to a Codex session when your quota resets. You can also set a countdown or pick a local time. The app detects your system language, and you can switch between English and Chinese in the top-right corner.

**[What’s new in v1.4.0](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/tag/v1.4.0)**

Waiting tasks and retries share one timer thread. The queue updates only the visible fields that change and checks each visible session lock once per refresh.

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

The queue shows the nearest deadline first, with finished tasks at the bottom. The countdown turns orange in the last minute. Each session title appears above a preview of its message.

1. Click **Add task** (Ctrl+N). Choose an account and search for a session by title, directory or ID.
2. Choose **After reset** for a detected reset plus a buffer (30 seconds by default), **Countdown** for a delay starting when you add the task, **Date & time** for a local date and time, or **Send now** for immediate delivery.
3. Write the message and check the session. Click **Add to queue** for a scheduled message or **Confirm send** for immediate delivery.
4. To edit a task, right-click the row and choose **Edit task**. You can also double-click it or press F2 or Enter.

![Add task dialog](docs/add-en.png)

Editing pauses delivery for that task and shows its scheduled local time. Changing the message keeps the original deadline and task number. Cancelling the edit restores the original schedule. If the deadline has passed, the app asks before sending the original message.

Tasks currently sending cannot be edited. Edit a finished task and choose **Requeue** to schedule it again.

**Keep the app open and the computer awake.** Closing the app cancels pending tasks. The CLI sends as the currently signed-in user. Choosing an account helps match reset data, but does not switch CLI accounts. Close the matching session in the desktop client to avoid a write conflict.

If reset information is missing or expired, check again or choose a different scheduling mode. The **Settings** section in **Add task** sets the detection scope and retry defaults for future tasks. When editing an existing task, these changes apply to that task only.

## Queue controls

- **Duplicate task** (Ctrl+D, or ⌘D on Mac) opens a prefilled form. The original keeps running. Confirm to create a separate task with a new number.
- **Copy message** copies the full text to your clipboard.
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
