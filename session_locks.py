"""Find the specific local Codex writer for a locked session, never by process name alone."""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import threading
import time

_LOCK = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.lock", re.I)
_CODEX = re.compile(r"codex(?:-(?:x86_64|aarch64)-(?:unknown-linux-(?:musl|gnu)|apple-darwin|pc-windows-msvc))?(?:\.exe)?", re.I)
_DECISION = threading.Lock()
_STOPPING = {}
_GRACE = 3.0
_FORCE_WAIT = 2.0


@dataclass(frozen=True)
class Writer:
    pid: int
    generation: int
    locks: frozenset
    server: bool
    desktop: bool = False


def _desktop_server(executable, args):
    # A terminal's managed daemon can also be an app-server. Leave it alone.
    if b"app-server" not in args or b"--managed-daemon" in args:
        return False
    folders = {part.casefold() for part in Path(executable).parts[:-1]}
    return bool(folders & {"chatgpt", "chatgpt.app", "codex.app"} or
                b"--mcp-launch-cwd" in args or b"--plugin-mcp-launch-cwd" in args)


def _regular_lock(path):
    info = path.lstat()
    return (_LOCK.fullmatch(path.name) and path.parent.name == "thread-writer-locks"
            and not path.parent.is_symlink() and stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1 and (os.name == "nt" or info.st_uid == os.getuid()))


def _file_id(info):
    return os.major(info.st_dev), os.minor(info.st_dev), info.st_ino


def _linux_writers():
    result = {}
    for line in Path("/proc/locks").read_text().splitlines():
        row = line.split()
        if len(row) < 8 or row[1:4] != ["FLOCK", "ADVISORY", "WRITE"]:
            continue
        major, minor, ino = row[5].split(":")
        result[(int(major, 16), int(minor, 16), int(ino))] = int(row[4])
    return result


def _linux_owner(path):
    writers = _linux_writers()
    pid = writers.get(_file_id(path.stat()))
    if not pid or pid <= 1 or pid == os.getpid():
        return None
    proc = Path("/proc") / str(pid)
    if proc.stat().st_uid != os.getuid():
        return None
    executable = (proc / "exe").readlink()
    if not _CODEX.fullmatch(executable.name):
        return None
    # Linux /proc/<pid>/stat field 22 is the process start time. The command
    # name, in parentheses, can contain spaces or additional parentheses.
    start = int((proc / "stat").read_text().rsplit(")", 1)[1].split()[19])
    args = (proc / "cmdline").read_bytes().split(b"\0")
    owned = set()
    for fd in (proc / "fd").iterdir():
        try:
            name = fd.readlink()
            if name.parent.name == "thread-writer-locks" and _LOCK.fullmatch(name.name):
                if writers.get(_file_id(fd.stat())) == pid:
                    owned.add(name)
        except FileNotFoundError:
            continue  # An unrelated descriptor closed during enumeration.
    if path not in owned:
        return None
    return Writer(pid, start, frozenset(owned), b"app-server" in args or b"daemon" in args,
                  _desktop_server(executable, args))


def _mac_owner(path):
    # macOS lsof reports the lock type ('W' for a whole-file write lock)
    # separately from open mode. Ignore readers and ordinary open descriptors.
    def lsof(*args):
        return subprocess.run(["/usr/sbin/lsof", "-nP", "-F0pculfn", *args],
                              capture_output=True, timeout=3, check=True).stdout.split(b"\0")

    def file_locks(fields):
        locked = False
        for field in fields:
            field = field.lstrip(b"\n")
            if field.startswith(b"f"):
                locked = False
            elif field == b"lW":
                locked = True
            elif locked and field.startswith(b"n"):
                file = Path(os.fsdecode(field[1:]))
                if file.parent.name == "thread-writer-locks" and _LOCK.fullmatch(file.name):
                    yield file

    candidates = []
    records = lsof("-a", "-u", str(os.getuid()), str(path))
    for field in records:
        field = field.lstrip(b"\n")
        if field.startswith(b"p"):
            pid = int(field[1:])
        elif field == b"lW":
            candidates.append(pid)
    if len(candidates) != 1 or candidates[0] in (0, 1, os.getpid()):
        return None
    pid = candidates[0]
    fields = lsof("-a", "-u", str(os.getuid()), "-p", str(pid))
    owned = frozenset(file_locks(fields))
    if path not in owned:
        return None
    result = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "lstart=,comm="],
                            env={"LC_ALL": "C"}, capture_output=True, text=True, timeout=2, check=True)
    stamp, name = result.stdout[:24], result.stdout[24:].strip()
    if not _CODEX.fullmatch(Path(name).name):
        return None
    command = subprocess.run(["/bin/ps", "-ww", "-p", str(pid), "-o", "command="],
                             capture_output=True, timeout=2, check=True).stdout.split()
    if not command:
        return None
    return Writer(pid, hash(stamp), owned, b"app-server" in command or b"daemon" in command,
                  _desktop_server(name, command))


def _owner(path):
    if not _regular_lock(path):
        return None
    if sys.platform.startswith("linux"):
        return _linux_owner(path)
    if sys.platform == "darwin":
        return _mac_owner(path)
    if os.name == "nt":
        from windows_writer import windows_owner
        return windows_owner(path, Writer, _CODEX)
    return None


def _terminate(owner, path, *, force=False, still_locked=None):
    """Revalidate the lock and process instance immediately before signalling."""
    if sys.platform.startswith("linux"):
        if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
            return False
        fd = os.pidfd_open(owner.pid)
        try:
            if _owner(path) != owner:
                return False
            signal.pidfd_send_signal(fd, signal.SIGKILL if force else signal.SIGTERM)
        finally:
            os.close(fd)
    elif sys.platform == "darwin":
        if _owner(path) != owner:
            return False
        os.kill(owner.pid, signal.SIGKILL if force else signal.SIGTERM)
    elif os.name == "nt":
        from windows_writer import terminate_writer
        # Restart Manager identifies openers. Check for an actual byte-range
        # lock again after the Windows process lookup, which can take seconds.
        return terminate_writer(owner, lambda: _owner(path) == owner and still_locked and still_locked())
    else:
        return False
    return True


def _wait_until_free(busy, timeout):
    deadline = time.monotonic() + timeout
    while busy():
        if time.monotonic() >= deadline:
            return False
        time.sleep(.06)
    return True


def release_writer(thread_id, homes, locked):
    """Stop the target's dedicated CLI or ChatGPT writer, never a whole process tree.

    Different sessions can share a ChatGPT writer. Only one worker signals
    that process instance. Each worker must check its own session afterwards.
    """
    filename = f"{thread_id}.lock"
    if not _LOCK.fullmatch(filename):
        return "blocked"
    homes = tuple(homes)

    def busy():
        return any(locked(thread_id, home) for home in homes)

    try:
        paths = {Path(home).resolve() / "thread-writer-locks" / filename
                 for home in homes if locked(thread_id, home)}
        if not paths:
            return "free"
        if len(paths) != 1:
            return "blocked"
        path, = paths
        owner = _owner(path)
        if not owner or owner.pid in (os.getpid(), os.getppid()) or path not in owner.locks:
            return "blocked" if busy() else "free"
        if not owner.desktop and (owner.server or len(owner.locks) > 1):
            return "shared"
        key = (owner.pid, owner.generation)
        with _DECISION:
            pending = _STOPPING.get(key)
            if pending is None:
                done = _STOPPING[key] = threading.Event()
        if pending is not None:
            pending.wait(_GRACE + _FORCE_WAIT + 6)
            return "blocked" if busy() else "free"

        try:
            if not busy() or not _terminate(owner, path, still_locked=lambda: locked(thread_id, path.parent.parent)):
                return "blocked" if busy() else "free"
            if not _wait_until_free(busy, _GRACE):
                # A slow shutdown isn't permission to stop a replacement
                # writer. _terminate verifies process start time and locks again.
                if not owner.desktop or os.name == "nt":
                    return "blocked"
                if not _terminate(owner, path, force=True) or not _wait_until_free(busy, _FORCE_WAIT):
                    return "blocked" if busy() else "free"
            return "desktop_released" if owner.desktop else "released"
        finally:
            with _DECISION:
                _STOPPING.pop(key, None)
                done.set()
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        # Another task or the user may have closed the process mid-inspection.
        return "blocked" if busy() else "free"
