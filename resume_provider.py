"""Supply a missing ChatGPT provider for one shared Codex session."""

import json
from pathlib import Path
import re

try:
    import tomllib
except ImportError:  # Python 3.10 source installs
    # Keep the optional backport and its packaging dependencies out of desktop builds.
    from importlib import import_module
    try:
        tomllib = import_module("tomli")
    except ImportError:
        tomllib = None


def _providers(home):
    """A missing file is an empty config. An unreadable one must not be overridden."""
    try:
        with (Path(home) / "config.toml").open("rb") as stream:
            providers = tomllib.load(stream).get("model_providers", {})
        return providers if isinstance(providers, dict) else None
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        return None


def resume_provider_args(thread, env):
    """Keep the selected login and its defaults. Only supply the thread's named entry."""
    key = thread.get("model_provider")
    if not thread.get("shared_history") or not env or not isinstance(key, str):
        return []
    if tomllib is None or not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        return []
    original, sender = env.get("CODEX_SQLITE_HOME"), env.get("CODEX_HOME")
    if not original or not sender or original == sender:
        return []
    existing = _providers(sender)
    if existing is None or key in existing:
        return []

    provider = (_providers(original) or {}).get(key)
    # These arguments are visible to other processes. Never pass credentials,
    # headers or endpoint overrides, or silently strip them and change routing.
    allowed = {"name", "requires_openai_auth", "wire_api", "supports_websockets"}
    if not isinstance(provider, dict) or provider.keys() - allowed:
        return []
    name = provider.get("name")
    if (not isinstance(name, str) or not name.isprintable() or not name.strip()
            or provider.get("requires_openai_auth") is not True
            or provider.get("wire_api", "responses") != "responses"
            or not isinstance(provider.get("supports_websockets", False), bool)):
        return []
    # The permitted values are strings and booleans, whose JSON literals are
    # valid inline TOML. Pass one argv element without involving a shell.
    fields = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in provider.items())
    return ["-c", f"model_providers.{key}={{{fields}}}"]
