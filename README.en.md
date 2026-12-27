# Codex Auto Resume · Windows / macOS / Linux

English · [简体中文](README.md)

Schedule a follow-up message for an existing Codex session. Send it after a quota reset, after a countdown or at a specific local time.

[Download the latest release](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest). The desktop builds include Python and Tk. You need a signed-in Codex CLI on your PATH to send messages.

| System | Download | Launch |
| --- | --- | --- |
| Windows | [Intel / AMD x64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-x64.exe) · [ARM64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-windows-arm64.exe) | Run the EXE. |
| macOS | [Apple silicon](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-macos-arm64.zip) · [Intel](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume-macos-x64.zip) | Unzip and open the app. |
| Linux | [x86_64](https://github.com/CLEMENTINE2021/codex-auto-resume/releases/latest/download/codex-auto-resume) | Run `chmod +x codex-auto-resume && ./codex-auto-resume` from the download directory. |

Windows builds are unsigned. macOS builds use an ad hoc signature and have not been notarized by Apple. Your OS may show a warning on first launch.

![English task queue with example sessions](docs/main-en.png)

## Schedule a message

1. Choose **After reset** to wait for a detected reset plus a buffer (30 seconds by default). Use **Countdown** for a delay starting when you add the task, or **Date & time** for a local date and time.
2. Write your message. The English default is “Continue”.
3. Click **New task**, choose an account and search by session title, directory or ID. Confirm the send time and click **Add to queue**. **Send now** bypasses the schedule.
4. Check **Queue** for the next countdown. Double-click a row to see the full message and session ID. Open **Activity** for logs.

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
