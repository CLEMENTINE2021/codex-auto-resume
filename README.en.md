# Codex Auto Resume · Windows / macOS / Linux

English · [简体中文](README.md)

**Codex Auto Resume** sends “Continue” or a custom message to a Codex session when your quota resets. You can also set a countdown or pick a local time. The app detects your system language, and you can switch between English and Chinese in the top-right corner.

**[What’s new in v1.2.0](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/tag/v1.2.0)** — The queue now fills the main window. Large countdowns and bold session names make it easy to see what’s next. Press **Ctrl+N** to choose a session, set the time and write your message in one window.

[Download the latest release](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest). The desktop builds include Python and Tk. You need a signed-in Codex CLI on your PATH to send messages.

| System | Download | Launch |
| --- | --- | --- |
| Windows | [Intel / AMD x64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-x64.exe) · [ARM64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-arm64.exe) | Run the EXE. |
| macOS | [Apple silicon](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-macos-arm64.zip) · [Intel](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-macos-x64.zip) | Unzip and open the app. |
| Linux | [x86_64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume) | Run `chmod +x codex-auto-resume && ./codex-auto-resume` from the download directory. |

Windows builds are unsigned. macOS builds use an ad hoc signature and have not been notarized by Apple. Your OS may show a warning on first launch.

![English task queue with example sessions](docs/main-en.png)

## Schedule a message

The queue shows the nearest deadline first, with finished tasks at the bottom. The countdown turns orange in the last minute. Each session title appears above a preview of its message.

1. Click **Add task** (Ctrl+N). Choose an account and search for a session by title, directory or ID.
2. Choose **After reset** for a detected reset plus a buffer (30 seconds by default), **Countdown** for a delay starting when you add the task, or **Date & time** for a local date and time.
3. Write the message, check the send time and click **Add to queue**. **Send now** bypasses the schedule.
4. Double-click a row or press Enter to see task details. Open **Activity** for logs.

![Add task dialog](docs/add-en.png)

**Keep the app open and the computer awake.** Closing the app cancels pending tasks. The CLI sends as the currently signed-in user. Choosing an account helps match reset data, but does not switch CLI accounts. Close the matching session in the desktop client to avoid a write conflict.

If reset information is missing or expired, check again or choose a different scheduling mode. In **Settings**, you can restrict detection to the selected session and adjust retries.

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
