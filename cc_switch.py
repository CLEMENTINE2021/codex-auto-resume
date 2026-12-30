"""Read CC Switch's managed Codex accounts. Nothing is written to CC Switch."""

from contextlib import closing
from itertools import chain
import json
from pathlib import Path
import sqlite3

from local_login import (ImportProblem, decode_jwt_payload, identity, import_directory,
                         login_info, save_import, validate_login)

_AUTH = "https://api.openai.com/auth"


def _read(path):
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _entries(path):
    records = _read(path).get("accounts")
    if not isinstance(records, dict):
        return
    for key, entry in records.items():
        if not isinstance(entry, dict):
            continue
        claims = decode_jwt_payload(entry.get("id_token"))
        auth = claims.get(_AUTH)
        auth = auth if isinstance(auth, dict) else {}
        workspace = entry.get("chatgpt_account_id") or auth.get("chatgpt_account_id")
        email = entry.get("email") or claims.get("email") or workspace
        if not isinstance(email, str) or not email or not isinstance(workspace, (str, type(None))):
            continue
        yield dict(key=key, email=email, chatgpt_account_id=workspace, source="cc-switch",
                   plan_type=auth.get("chatgpt_plan_type") or "unknown"), entry


def _candidate(record, account, entry):
    if not isinstance(record, dict) or record.get("auth_mode", "chatgpt") != "chatgpt":
        return
    tokens = record.get("tokens")
    workspace = account["chatgpt_account_id"]
    if not workspace or not isinstance(tokens, dict) or tokens.get("account_id") != workspace:
        return
    access = decode_jwt_payload(tokens.get("access_token"))
    auth = access.get(_AUTH)
    if not isinstance(auth, dict) or auth.get("chatgpt_account_id") != workspace:
        return
    managed = decode_jwt_payload(entry.get("id_token"))
    original = decode_jwt_payload(tokens.get("id_token"))
    for claims in (managed, original):
        email = claims.get("email")
        if email and (not isinstance(email, str) or email.casefold() != account["email"].casefold()):
            return
    # Some saved logins carry the user's personal ID token after switching
    # workspaces. Only the managed ID for this exact user and workspace fits.
    original_auth = original.get(_AUTH)
    use_managed = not isinstance(original_auth, dict) or original_auth.get("chatgpt_account_id") != workspace
    if use_managed:
        if not access.get("sub") or access["sub"] != managed.get("sub") or original.get("sub") != access["sub"]:
            return
        managed_auth = managed.get(_AUTH)
        if not isinstance(managed_auth, dict) or managed_auth.get("chatgpt_account_id") != workspace:
            return
    if managed.get("sub") and access.get("sub") and managed["sub"] != access["sub"]:
        return
    limited = {"tokens": {"id_token": entry.get("id_token") if use_managed else tokens.get("id_token"),
                          "access_token": tokens.get("access_token"), "account_id": workspace}}
    if isinstance(record.get("last_refresh"), str):
        limited["last_refresh"] = record["last_refresh"]
    try:
        info = validate_login(limited)
    except ImportProblem:
        return
    if identity(info) == identity(account):
        return info["expires"], limited


def _provider_logins(path):
    """Some CC Switch versions keep a native Codex login on the provider."""
    database = Path(path).with_name("cc-switch.db")
    try:
        if not database.is_file():
            return
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro",
                                     uri=True, timeout=0.15)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            query = ("SELECT settings_config FROM providers WHERE app_type='codex' "
                     "AND instr(settings_config, ?) > 0")
            for (config,) in db.execute(query, ('"access_token"',)):
                try:
                    settings = json.loads(config)
                except (ValueError, TypeError):
                    continue
                if isinstance(settings, dict):
                    yield settings.get("auth")
    except (OSError, sqlite3.Error):
        # Missing tables, a busy upgrade or an older database aren't fatal.
        return


def source_signature(path, current):
    """Watch only the small login files. The usage database changes on every request."""
    stats = []
    for file in (Path(path), Path(path).with_name("codex-login-stash.json"), Path(current)):
        try:
            stat = file.stat()
            stats.append((stat.st_ino, stat.st_size, stat.st_mtime_ns))
        except OSError:
            stats.append(None)
    return tuple(stats)


def _catalog(path, current, *, target=None):
    entries = [(account, entry) for account, entry in _entries(path)
               if target is None or identity(account) == target]
    if not entries:
        return {}
    stash = _read(Path(path).with_name("codex-login-stash.json")).get("logins")
    records = {}
    saved = stash.values() if isinstance(stash, dict) else ()
    for record in chain(saved, _provider_logins(path)):
        tokens = record.get("tokens") if isinstance(record, dict) else None
        if isinstance(tokens, dict) and isinstance(tokens.get("account_id"), str):
            records.setdefault(tokens["account_id"], []).append(record)
    active = _read(current)
    result = {}
    for account, entry in entries:
        key = identity(account)
        if key not in result:
            result[key] = (dict(account, expires=0), None)
        # Some versions keep an access token on the managed entry itself.
        direct = {"tokens": {"account_id": key[0], "id_token": entry.get("id_token"),
                             "access_token": entry.get("access_token")}}
        for record in (direct, *records.get(key[0], ()), active):
            match = _candidate(record, account, entry)
            if match and match[0] > result[key][0]["expires"]:
                result[key] = (dict(account, expires=match[0]), match[1])
    return result


def sync_accounts(root, path, current, *, excluded=(), only_home=None):
    """Link usable managed logins, or refresh only the already-bound sender.

    The current CLI is just one possible source. Never change the global login,
    resurrect a logged-out task, or hand CC Switch's renewable grant to a CLI.
    """
    target = None
    if only_home is not None:
        login = login_info(root, Path(only_home) / "auth.json", only_home)
        if not login or login["source"] != "import":
            return []
        target = identity(login)
    homes = []
    for key, (info, data) in _catalog(path, current, target=target).items():
        home = str(import_directory(root, info))
        if home in excluded or (only_home is not None and home != only_home):
            continue
        existing = login_info(root, Path(home) / "auth.json", home)
        if existing and identity(existing) != key:
            continue
        if existing and existing["is_live"] and existing["expires"] >= info["expires"]:
            homes.append(home)
        elif data:
            try:
                homes.append(save_import(root, data, info))
            except ImportProblem:
                # A concurrent import may have installed a newer login. A
                # broken or conflicting home must not block the other users.
                continue
    return homes


def preview_accounts(path, current, root=None, homes=()):
    """Only a linked, valid login counts as saved after a CC Switch change."""
    saved = {}
    for home in homes:
        login = login_info(root, Path(home) / "auth.json", home)
        if login and login["is_live"]:
            key = identity(login)
            # A renewable CLI login doesn't need a temporary copy or an
            # artificial deadline. Prefer it to any temporary copy.
            expires = login.get("expires", float("inf"))
            saved[key] = max(saved.get(key, 0), expires)

    accounts = []
    for key, (info, _) in _catalog(path, current).items():
        expires = saved.get(key, 0)
        if expires and expires >= info["expires"]:
            info.update(status="switch_saved", expires=expires if expires != float("inf") else 0)
        elif info["expires"]:
            info["status"] = "switch_update" if expires else "switch_ready"
        else:
            info["status"] = "switch_no_login"
        accounts.append(info)
    return accounts


def import_accounts(root, path, current, selected):
    # Recheck every selection against a fresh, single read of the source files.
    catalog = _catalog(path, current)
    homes, failures = [], []
    seen = set()
    for confirmed in selected:
        key = identity(confirmed)
        if key in seen or confirmed.get("status") == "switch_saved":
            continue
        seen.add(key)
        info, data = catalog.get(key, (None, None))
        try:
            if not data or info["key"] != confirmed["key"]:
                raise ImportProblem("import_changed")
            homes.append(save_import(root, data, confirmed))
        except ImportProblem as exc:
            failures.append((confirmed["email"], str(exc)))
    return homes, failures
