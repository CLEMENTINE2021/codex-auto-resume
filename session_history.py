"""Read Codex's local thread index without moving chat logs between accounts."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3

from local_login import session_owner


def open_sqlite_readonly(db_path):
    return sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True, timeout=1)


def read_threads(path, limit, owners=None, *, recents=False):
    """Read either the local Recents list or separate pages for specific creators."""
    if limit <= 0 or not os.path.isfile(path):
        return []
    result = []
    try:
        with closing(open_sqlite_readonly(path)) as conn:
            fields = {col[1] for col in conn.execute("PRAGMA table_info(threads)")}
            scoped = {"creator_account_id", "creator_user_id"} <= fields
            # Older indexes cannot verify creator changes before cross-account resume.
            if recents and not scoped:
                return []
            name = "name" if "name" in fields else "NULL"
            activity = "COALESCE(recency_at, updated_at)" if "recency_at" in fields else "updated_at"
            creator = "creator_account_id, creator_user_id" if scoped else "NULL, NULL"
            provider = "model_provider" if "model_provider" in fields else "NULL"
            sql = f"""SELECT id, cwd, title, {name}, {activity}, rollout_path, source, {creator}, {provider}
                     FROM threads
                     WHERE archived = 0 AND source NOT LIKE '%guardian%'"""
            if "thread_source" in fields:
                sql += " AND COALESCE(thread_source, '') != 'subagent'"
            filter_creator = scoped and not recents
            if filter_creator:
                sql += " AND creator_account_id IS ? AND creator_user_id IS ?"
            sql += f" ORDER BY {activity} DESC, updated_at DESC"
            requested = (owners or (None,)) if filter_creator else (None,)
            for requested_owner in dict.fromkeys(requested):
                params = (requested_owner or (None, None)) if filter_creator else ()
                # Deleted rollouts can remain indexed. Count only usable rows.
                found = 0
                for row in conn.execute(sql, params):
                    tid, cwd, title, label, updated, rollout, source, workspace, user, provider_id = row
                    if scoped and not local_rollout(Path(path).parent, rollout):
                        continue
                    if (workspace is None) != (user is None):
                        continue
                    title = (title or "").replace("\n", " ").strip()[:90]
                    label = (label or "").replace("\n", " ").strip()[:90]
                    thread = dict(id=tid, cwd=cwd or "", title=label or title,
                                  updated_at=updated or 0, rollout_path=rollout, source=source)
                    if label and title != label:
                        thread["original_title"] = title
                    if workspace is not None:
                        thread["owner"] = (workspace, user)
                    if provider_id:
                        thread["model_provider"] = provider_id
                    result.append(thread)
                    found += 1
                    if found >= limit:
                        break
    except (sqlite3.Error, OSError):
        return []
    return result


def other_local_sessions(recents, account):
    """Bind a separate sender to a default-home thread without changing its creator."""
    sender = session_owner(account)
    if sender:
        for thread in recents:
            if thread.get("owner") != sender:
                yield dict(thread, shared_history=True, resume_as=sender)


def collect_sessions(profiles, load, default_home, limit=150):
    """Route owned default-home sessions to a matching login, never by plan or title."""
    profiles = list(profiles)
    sessions = {p.get("home"): [] for p in profiles}
    by_owner = {}
    for profile in profiles:
        home = profile.get("home")
        owner = session_owner(profile)
        if owner:
            by_owner.setdefault(owner, home)
        if home:
            local = load(home=home, owners=(owner, None)) if owner else load(home=home)
            sessions[home].extend(local)
    if not profiles:
        return sessions
    owners = list(by_owner)
    if None in sessions:
        owners.append(None)
    if by_owner:
        shared = load(owners=owners)
    elif None in sessions:
        shared = load()
    else:
        shared = []
    for thread in shared:
        owner = thread.get("owner")
        if owner:
            if owner not in by_owner:
                continue
            dest = by_owner[owner]
            if dest:
                if not local_rollout(default_home, thread.get("rollout_path")):
                    continue
                thread = dict(thread, shared_history=True)
        elif None in sessions:
            # A legacy row has no verifiable account. Leave it in the original home.
            dest = None
        else:
            continue
        sessions[dest].append(thread)
    for rows in sessions.values():
        rows.sort(key=lambda t: t.get("updated_at") or 0, reverse=True)
        del rows[limit:]
    return sessions


def local_rollout(home, path):
    if not path:
        return False
    try:
        file = Path(path).resolve()
        return file.is_relative_to(Path(home).resolve() / "sessions") and file.is_file()
    except (OSError, ValueError, RuntimeError):
        return False


def still_owned(thread, account, default_home):
    """Recheck sender, creator and file against the confirmed selection on every attempt."""
    owner = thread.get("owner")
    sender = thread.get("resume_as", owner)
    if not sender or sender != session_owner(account):
        return False
    if sender != owner and (not thread.get("shared_history") or thread.get("confirmed_for") != sender):
        return False
    home = default_home if thread.get("shared_history") else account.get("home") or default_home
    return still_indexed(thread, home)


def still_indexed(thread, home):
    """Check the queued UUID, origin and rollout path before any handoff."""
    owner = thread.get("owner")
    try:
        with closing(open_sqlite_readonly(Path(home) / "state_5.sqlite")) as conn:
            sql = """SELECT rollout_path, cwd FROM threads WHERE id=? AND archived=0
                     AND creator_account_id IS ? AND creator_user_id IS ?"""
            params = (thread["id"], *(owner or (None, None)))
            if thread.get("model_provider"):
                sql += " AND model_provider = ?"
                params += (thread["model_provider"],)
            record = conn.execute(sql, params).fetchone()
        return bool(record and record[0] == thread["rollout_path"] and
                    (record[1] or "") == thread.get("cwd") and local_rollout(home, record[0]))
    except (OSError, sqlite3.Error):
        return False
