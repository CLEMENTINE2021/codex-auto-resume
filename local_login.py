"""Validate and save short-lived Codex logins in separate app-owned homes."""

import base64
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time


_IMPORT_LOCK = threading.Lock()


class ImportProblem(Exception):
    """Only a localization key, never a path or credential."""


def decode_jwt_payload(token):
    # For display and expiry checks only. Codex authenticates with the service.
    try:
        part = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return data if isinstance(data, dict) else {}
    except (ValueError, IndexError, TypeError, AttributeError):
        return {}


def identity(account):
    if not account:
        return None
    return account.get("chatgpt_account_id"), account["email"].casefold()


def session_owner(account):
    """Codex scopes history to both a workspace and a user within it."""
    if account and account.get("chatgpt_account_id") and account.get("chatgpt_user_id"):
        return account["chatgpt_account_id"], account["chatgpt_user_id"]
    return None


def import_directory(root, account):
    # Each workspace/user pair retains its own sessions on reimport.
    key = json.dumps(identity(account), separators=(",", ":")).encode()
    return Path(root).resolve() / "auto-resume-accounts" / ("local-" + hashlib.sha256(key).hexdigest()[:24])


def _expiry(tokens):
    value = decode_jwt_payload(tokens.get("access_token")).get("exp")
    return value if type(value) in (int, float) and 0 < value < 253402214400 else 0


def _metadata(data):
    tokens = data.get("tokens") or {}
    claims = decode_jwt_payload(tokens.get("id_token"))
    auth = claims.get("https://api.openai.com/auth") or {}
    account_id = tokens.get("account_id") or auth.get("chatgpt_account_id")
    email = claims.get("email") or account_id
    if not isinstance(email, str) or not email or (account_id and not isinstance(account_id, str)):
        return None
    return dict(key="codex-auth-json",
                email=email, chatgpt_account_id=account_id, home=None,
                plan_type=auth.get("chatgpt_plan_type") or "unknown",
                is_live=True, source="auth.json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
        return data, _metadata(data)
    except (OSError, ValueError, TypeError, AttributeError):
        return {}, None


def login_info(root, path, home=None):
    data, info = _read(path)
    if not info:
        return None
    if home:
        info.update(home=home, key="home:" + home)
        if Path(home) == import_directory(root, info):
            info["source"] = "import"
    else:
        # Changing the current CLI login must not silently retarget a draft.
        info["key"] = "current:" + json.dumps(identity(info))
    try:
        expires = validate_login(data)["expires"]
    except ImportProblem:
        info["is_live"] = False
    else:
        access = decode_jwt_payload(data["tokens"]["access_token"])
        auth = access.get("https://api.openai.com/auth") or {}
        user = auth.get("chatgpt_user_id") or auth.get("user_id")
        if isinstance(user, str) and user and auth.get("chatgpt_account_id") == info["chatgpt_account_id"]:
            info["chatgpt_user_id"] = user
        if info["source"] == "import" or not data["tokens"].get("refresh_token"):
            info["expires"] = expires
    return info


def validate_login(data):
    try:
        info = _metadata(data)
    except (TypeError, AttributeError):
        info = None
    if not info or data.get("auth_mode", "chatgpt") != "chatgpt":
        raise ImportProblem("import_missing")
    tokens = data["tokens"]
    if not info["chatgpt_account_id"] or not decode_jwt_payload(tokens.get("id_token")):
        raise ImportProblem("import_missing")
    expires = _expiry(tokens)
    if not expires:
        raise ImportProblem("import_missing")
    if expires <= time.time():
        raise ImportProblem("import_expired")
    id_claims = decode_jwt_payload(tokens["id_token"])
    access = decode_jwt_payload(tokens["access_token"])
    for claims in (id_claims, access):
        auth = claims.get("https://api.openai.com/auth") or {}
        if not isinstance(auth, dict) or auth.get("chatgpt_account_id") not in (None, info["chatgpt_account_id"]):
            raise ImportProblem("import_changed")
    if id_claims.get("sub") and access.get("sub") and id_claims["sub"] != access["sub"]:
        raise ImportProblem("import_changed")
    profile = access.get("https://api.openai.com/profile")
    if isinstance(profile, dict) and profile.get("email") and id_claims.get("email"):
        if not isinstance(profile["email"], str) or profile["email"].casefold() != info["email"].casefold():
            raise ImportProblem("import_changed")
    info["expires"] = expires
    return info


def preview_import(path):
    return validate_login(_read(path)[0])


def import_current(root, path, confirmed):
    # Re-read on confirmation in case CC Switch selected a different account.
    return save_import(root, _read(path)[0], confirmed)


def save_import(root, data, confirmed):
    # The watcher, manual import and simultaneous sends may see different
    # generations. Serialize the compare and replace, never the CLI processes.
    with _IMPORT_LOCK:
        return _save_import(root, data, confirmed)


def _save_import(root, data, confirmed):
    info = validate_login(data)
    if identity(info) != identity(confirmed) or info["expires"] != confirmed["expires"]:
        raise ImportProblem("import_changed")
    home = import_directory(root, info)
    target = home / "auth.json"
    try:
        for directory in (home.parent, home):
            directory.mkdir(mode=0o700, exist_ok=True)
            if directory.resolve() != directory or directory.is_symlink():
                raise ImportProblem("import_write")
        if os.name != "nt" and (home.stat().st_mode & 0o077 or home.stat().st_uid != os.getuid()):
            raise ImportProblem("import_write")
        if target.is_symlink():
            raise ImportProblem("import_write")
        previous = None
        if target.exists():
            previous, stored = _read(target)
            if identity(stored) != identity(info) or previous["tokens"].get("refresh_token"):
                raise ImportProblem("import_conflict")
            if _expiry(previous["tokens"]) > info["expires"]:
                raise ImportProblem("import_older")
        # Never clone the renewable grant, API key or other accounts. The CLI
        # expects a string for refresh_token, even for a non-renewable copy.
        tokens = data["tokens"]
        snapshot = {"auth_mode": "chatgpt",
                    "tokens": {"id_token": tokens["id_token"], "access_token": tokens["access_token"],
                               "account_id": info["chatgpt_account_id"], "refresh_token": ""}}
        if isinstance(data.get("last_refresh"), str):
            snapshot["last_refresh"] = data["last_refresh"]
        if previous == snapshot:
            return str(home)
        pending = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=home, delete=False)
        try:
            with pending:
                json.dump(snapshot, pending)
            os.replace(pending.name, target)
        finally:
            Path(pending.name).unlink(missing_ok=True)
    except OSError:
        raise ImportProblem("import_write") from None
    return str(home)
