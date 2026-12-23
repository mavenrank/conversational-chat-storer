"""Runtime configuration.

Every storage root can be overridden with an environment variable, which is what
makes the app testable against fixtures and usable on machines where a tool
stores data somewhere non-standard (WSL, portable installs, relocated
``globalStorage``).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

_ENV_PREFIX = "CCSWEB_"


class Settings(BaseModel):
    """Resolved paths and tunables."""

    claude_root: Path
    gemini_root: Path
    opencode_root: Path
    kilocode_root: Path
    codex_root: Path

    #: Where normalised session snapshots are kept. Owned by this app, so
    #: history survives a source tool pruning or being reinstalled.
    archive_root: Path

    #: Payloads at or above this size are elided from session responses and
    #: fetched on demand when the user expands the block.
    elide_threshold_bytes: int = 2_000

    #: Sessions whose index entry is older than this are re-read from disk.
    index_ttl_seconds: int = 5

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    #: Where the CCS web app is served; links to chats handed to other apps use it.
    ui_url: str = os.environ.get("CCSWEB_UI_URL", "http://127.0.0.1:8787")


def device_name() -> str:
    """How this machine is labelled on the others (``CCSWEB_DEVICE`` overrides)."""
    import socket

    raw = os.environ.get(f"{_ENV_PREFIX}DEVICE") or socket.gethostname()
    return raw.removesuffix(".local")


def access_token() -> str:
    """Shared secret other machines must send; ``CCSWEB_TOKEN`` or ``~/.ccsweb/token``."""
    raw = os.environ.get(f"{_ENV_PREFIX}TOKEN")
    if raw:
        return raw.strip()
    try:
        return (Path.home() / ".ccsweb" / "token").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def allowed_clients() -> set[str]:
    """Addresses trusted without a token: ``CCSWEB_ALLOW_FROM`` or ``~/.ccsweb/allow``.

    Meant for Tailscale addresses. WireGuard binds a tailnet IP to one device's
    key, so another machine cannot pretend to be an allowed one, and no shared
    secret has to be copied between machines.
    """
    raw = os.environ.get(f"{_ENV_PREFIX}ALLOW_FROM")
    if raw is None:
        try:
            raw = (Path.home() / ".ccsweb" / "allow").read_text(encoding="utf-8")
        except OSError:
            raw = ""
    return {part.strip() for part in raw.replace(",", " ").split() if part.strip()}


def extra_hosts() -> set[str]:
    """Extra names this machine is reached by (``CCSWEB_ALLOWED_HOSTS``), e.g. MagicDNS."""
    raw = os.environ.get(f"{_ENV_PREFIX}ALLOWED_HOSTS", "")
    return {part.strip() for part in raw.replace(",", " ").split() if part.strip()}


def _path_from_env(name: str, default: Path) -> Path:
    raw = os.environ.get(f"{_ENV_PREFIX}{name}")
    return Path(raw).expanduser() if raw else default


def _windows_appdata() -> Path:
    """VS Code's user-data parent: %APPDATA% on Windows, its equivalents elsewhere."""
    import sys

    raw = os.environ.get("APPDATA")
    if raw:
        return Path(raw)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    if sys.platform.startswith("linux"):
        return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return Path.home() / "AppData" / "Roaming"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    home = Path.home()
    return Settings(
        claude_root=_path_from_env("CLAUDE_ROOT", home / ".claude"),
        gemini_root=_path_from_env("GEMINI_ROOT", home / ".gemini"),
        opencode_root=_path_from_env("OPENCODE_ROOT", home / ".local" / "share" / "opencode"),
        kilocode_root=_path_from_env(
            "KILOCODE_ROOT",
            _windows_appdata() / "Code" / "User" / "globalStorage" / "kilocode.kilo-code",
        ),
        codex_root=_path_from_env("CODEX_ROOT", home / ".codex"),
        archive_root=_path_from_env("ARCHIVE_ROOT", home / ".ccsweb" / "archive"),
        elide_threshold_bytes=int(os.environ.get(f"{_ENV_PREFIX}ELIDE_THRESHOLD", "2000")),
    )
