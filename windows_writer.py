"""Identify the sole local Codex opener of an already locked file on Windows."""

import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess


class UniqueProcess(c.Structure):
    _fields_ = [("pid", w.DWORD), ("start", w.FILETIME)]


class ProcessInfo(c.Structure):
    _fields_ = [("process", UniqueProcess), ("name", w.WCHAR * 256),
                ("service", w.WCHAR * 64), ("kind", w.DWORD), ("status", w.DWORD),
                ("session", w.DWORD), ("restartable", w.BOOL)]


def _stamp(value):
    return value.dwHighDateTime << 32 | value.dwLowDateTime


def _opener(path):
    # Restart Manager reports open handles, not ownership of a byte-range
    # lock. Only accept a single opener while the lock probe still fails.
    rm = c.WinDLL("rstrtmgr")
    session = w.DWORD()
    key = c.create_unicode_buffer(33)
    if rm.RmStartSession(c.byref(session), 0, key):
        return None
    try:
        files = (w.LPCWSTR * 1)(str(path))
        if rm.RmRegisterResources(session, 1, files, 0, None, 0, None):
            return None
        needed, count, info, reasons = w.UINT(), w.UINT(1), ProcessInfo(), w.DWORD()
        if rm.RmGetList(session, c.byref(needed), c.byref(count), c.byref(info), c.byref(reasons)):
            return None
        if count.value == 1 and info.process.pid > 4 and not info.service:
            return info.process.pid, _stamp(info.process.start)
    finally:
        rm.RmEndSession(session)


def windows_owner(path, writer, pattern):
    opener = _opener(path)
    if not opener:
        return None
    pid, generation = opener
    # Query only this process. Keep command lines and user SIDs in PowerShell.
    # Only the desktop app-server and dedicated CLI are eligible to stop.
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = f"""
    $ErrorActionPreference = 'Stop'
    $p = Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'
    $owner = Invoke-CimMethod -InputObject $p -MethodName GetOwnerSid
    if ($owner.Sid -ne [Security.Principal.WindowsIdentity]::GetCurrent().User.Value) {{exit 1}}
    if ($p.SessionId -ne [Diagnostics.Process]::GetCurrentProcess().SessionId) {{exit 1}}
    [IO.Path]::GetFileName($p.ExecutablePath)
    if ($p.CommandLine -match '\\sapp-server(\\s|$)' -and $p.CommandLine -notmatch '--managed-daemon' -and
        ($p.CommandLine -match '--(?:plugin-)?mcp-launch-cwd' -or $p.ExecutablePath -match 'ChatGPT|OpenAI.Codex')) {{
        'desktop'
    }} elseif ($p.CommandLine -match '^\\s*(?:"[^"]+"|\\S+)\\s*(?:(?:exec|resume|tui)(?:\\s|$)|$)') {{
        'dedicated'
    }} else {{ 'shared' }}
    """
    result = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                            check=True, timeout=5)
    name, mode = result.stdout.decode("ascii").splitlines()
    if pattern.fullmatch(name):
        return writer(pid, generation, frozenset({path}), mode != "dedicated", mode == "desktop")


def terminate_writer(owner, verify):
    api = c.WinDLL("kernel32")
    api.OpenProcess.restype = w.HANDLE
    handle = w.HANDLE(api.OpenProcess(0x1001, False, owner.pid))  # QUERY_LIMITED_INFORMATION | TERMINATE
    if not handle:
        return False
    try:
        times = [w.FILETIME() for _ in range(4)]
        if not api.GetProcessTimes(handle, *(c.byref(val) for val in times)):
            return False
        return (_stamp(times[0]) == owner.generation and verify()
                and bool(api.TerminateProcess(handle, 1)))
    finally:
        api.CloseHandle(handle)
