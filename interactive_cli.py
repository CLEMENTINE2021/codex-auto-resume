"""Open one interactive Codex session in a native terminal."""

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

from resume_provider import resume_provider_args


_TERMINALS = {
    "xdg-terminal-exec": ["-e"],
    "x-terminal-emulator": ["-e"],
    "kitty": [],
    "foot": [],
    "ghostty": ["-e"],
    "alacritty": ["-e"],
    "wezterm": ["start", "--"],
    "gnome-terminal": ["--"],
    "konsole": ["-e"],
    "xfce4-terminal": ["-x"],
    "xterm": ["-e"],
}

# A terminal server may supply its own environment. Set these again inside it
# so a reused window cannot silently select a different login or database.
_INHERITED_OVERRIDES = (
    "CODEX_SQLITE_HOME", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN",
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_ORG_ID", "OPENAI_ORGANIZATION",
    "OPENAI_PROJECT_ID", "OPENAI_ACCESS_TOKEN", "CHATGPT_BASE_URL",
)


def account_env(base, home):
    if not home:
        return base
    env = (base if base is not None else os.environ).copy()
    env["CODEX_HOME"] = home
    for name in _INHERITED_OVERRIDES:
        env.pop(name, None)
    return env


def _linux_terminal():
    preferred = os.environ.get("TERMINAL", "")
    for name in (preferred, *_TERMINALS):
        flags = _TERMINALS.get(os.path.basename(name))
        if flags is not None and (exe := shutil.which(name)):
            return [exe, *flags]
    raise FileNotFoundError("No supported terminal emulator")


def _windows_cli(executable):
    # Never pass the prompt to cmd.exe, including via npm's codex.cmd shim.
    if executable.lower().endswith(".exe"):
        return [executable]
    folder = Path(executable).parent
    entry = folder / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    node = folder / "node.exe"
    node = str(node) if node.is_file() else shutil.which("node.exe")
    if node and entry.is_file():
        return [node, str(entry)]
    raise FileNotFoundError("Cannot locate codex.exe or the Codex npm entry point")


def _mac_terminal(command, cwd):
    # A private .command file keeps the message out of Terminal's shell history.
    # Wait for Terminal to read it before cleaning up, including on launch failure.
    with tempfile.TemporaryDirectory(prefix="codex-") as tmp:
        script = Path(tmp) / "Codex.command"
        script.write_text(
            '#!/bin/sh\n/bin/rm -f "$0"\n'
            f'cd {shlex.quote(cwd)} || exit 1\nexec {shlex.join(command)}\n',
            encoding="utf-8",
        )
        script.chmod(0o700)
        subprocess.run(["/usr/bin/open", "-a", "Terminal", str(script)], check=True, timeout=10)
        deadline = time.monotonic() + 10
        while script.exists():
            if time.monotonic() >= deadline:
                raise TimeoutError("Terminal did not start the command")
            time.sleep(0.05)


def open_cli(codex, thread, message, env):
    """Hand the prompt to the TUI. Return a child to reap, not a send receipt."""
    # A running server may have a different login or SQLite home.
    flags = ["--no-daemon"] if thread.get("shared_history") or (env and env.get("CODEX_HOME")) else []
    flags.extend(resume_provider_args(thread, env))
    return launch_terminal(codex, thread["cwd"], ["resume", *flags, "--cd", os.path.abspath(thread["cwd"]),
                                                 "--", thread["id"], message], env)


def launch_terminal(codex, cwd, args, env):
    cwd = os.path.abspath(cwd)
    if not os.path.isdir(cwd):
        raise NotADirectoryError(cwd)
    exe = os.path.abspath(codex)
    command = [exe, *args]
    if env and env.get("CODEX_HOME") and sys.platform != "win32":
        unset = [flag for key in _INHERITED_OVERRIDES if key not in env for flag in ("-u", key)]
        paths = [key + "=" + env[key] for key in ("CODEX_HOME", "CODEX_SQLITE_HOME") if env.get(key)]
        command = ["/usr/bin/env", *unset, *paths, *command]
    if sys.platform == "darwin":
        _mac_terminal(command, cwd)
        return None
    if sys.platform == "win32":
        proc = subprocess.Popen([*_windows_cli(exe), *args], cwd=cwd, env=env,
                                creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        proc = subprocess.Popen([*_linux_terminal(), *command], cwd=cwd, env=env,
                                start_new_session=True)
    # A terminal may stay alive or delegate to an existing server and exit.
    try:
        rc = proc.wait(timeout=0.4)
    except subprocess.TimeoutExpired:
        return proc
    if rc:
        raise OSError(f"Terminal exited with code {rc}")
    return None
