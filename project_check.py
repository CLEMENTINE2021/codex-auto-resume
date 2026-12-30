"""Preflight a background resume without opening a session or changing Codex trust."""

from dataclasses import dataclass
from pathlib import Path

from resume_provider import tomllib


@dataclass(frozen=True)
class ProjectCheck:
    directory: tuple | None
    mode: str


def _trust(home, path):
    """Trust applies only to an exact, canonical entry. Never inherit from a parent."""
    if tomllib is None:
        return None
    try:
        with (Path(home) / "config.toml").open("rb") as stream:
            projects = tomllib.load(stream).get("projects", {})
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        return "invalid"
    if not isinstance(projects, dict):
        return "invalid"
    result = None
    for key, project in projects.items():
        if Path(key) != path:
            continue
        if not isinstance(project, dict):
            return "invalid"
        level = project.get("trust_level")
        if level is None:
            continue
        if level != "trusted":
            return "untrusted"
        result = level
    return result


def check_project(cwd, sender, original=None):
    """Determine the minimum launch options for this specific working directory."""
    if not cwd:
        return ProjectCheck(None, "missing_project")
    try:
        path = Path(cwd).resolve(strict=True)
        if not path.is_dir():
            return ProjectCheck(None, "missing_project")
        info = path.stat()
        directory = (path, info.st_dev, info.st_ino)
    except (OSError, RuntimeError, ValueError):
        return ProjectCheck(None, "missing_project")
    trust = _trust(sender, path)
    if original and original != sender:
        source = _trust(original, path)
        if source in ("untrusted", "invalid") or trust is None:
            trust = source
    if trust == "untrusted":
        return ProjectCheck(directory, "cli_untrusted")
    if trust == "invalid":
        return ProjectCheck(directory, "cli_config")
    # Codex exec looks for a worktree pointer or .git/HEAD. An empty .git
    # directory is insufficient, even when the CLI has a trust record.
    for parent in (path, *path.parents):
        git = parent / ".git"
        if git.is_file() or (git / "HEAD").is_file():
            return ProjectCheck(directory, "git")
    return ProjectCheck(directory, "trusted" if trust == "trusted" else "ask")


def project_args(check, previous):
    """An explicit one-task approval is valid only for the same directory object."""
    if previous and check.directory != previous.directory:
        return None
    if check.mode == "git":
        return []
    if check.mode == "trusted" or (check.mode == "ask" and previous and previous.mode == "approved"):
        return ["--skip-git-repo-check"]
    return None
