"""Source adapter protocol.

Each supported tool implements one adapter. Adapters are read-only: they never
write to a tool's storage, so running ccsweb can never corrupt or lock a live
session.

Two-phase contract:

``list_sessions`` must be cheap. It is called on every list refresh and should
avoid parsing full transcripts.

``get_session`` is called for one session at a time and may do the expensive
work.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Hashable, Iterable
from pathlib import Path

from ccsweb.models import SessionDetail, SessionSummary, SourceId


class SourceAdapter(ABC):
    """Read chat history out of one tool's native storage."""

    #: Stable identifier used in composite session ids and API routes.
    source_id: SourceId

    #: Human-readable name for the UI.
    display_name: str

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or self.default_root()

    @staticmethod
    @abstractmethod
    def default_root() -> Path:
        """Where this tool stores data when not overridden by config."""

    def is_available(self) -> bool:
        """True when this tool's storage exists on this machine."""
        return self.root.exists()

    def watch_paths(self) -> list[Path]:
        """Where a change means the listing may have changed."""
        return [self.root]

    def is_relevant(self, path: Path) -> bool:
        """Whether a changed file under :meth:`watch_paths` can affect the listing."""
        return True

    #: Re-read at most this often when the watcher reports changes: for sources
    #: whose every read costs something even when little changed.
    min_gap: float = 0.0

    #: Seconds after a chat's last update during which a "running" or "unknown"
    #: status can still change with time alone. 0: statuses never age.
    status_window: float = 0.0

    def stamp(self) -> Hashable | None:
        """A cheap token that changes whenever :meth:`list_sessions` could.

        Built from file metadata only (``stat``), never from contents, so checking
        it costs nothing to the disk. ``None`` means "cannot tell": always list.
        """
        return None

    @abstractmethod
    def list_sessions(self) -> list[SessionSummary]:
        """Return every session, including subagent runs.

        Subagent runs must be flagged with ``is_subagent`` and
        ``parent_session_id`` rather than omitted, so the registry can attach
        them to their parent and the UI can still search them.
        """

    @abstractmethod
    def get_session(self, session_id: str) -> SessionDetail | None:
        """Load one full transcript, or ``None`` if it is unknown."""


def file_stamps(paths: Iterable[Path]) -> tuple:
    """``(path, mtime_ns, size)`` for each file that exists, sorted: a change token.

    An empty SQLite WAL holds no changes, however often its owner resets it (Codex
    does every few minutes), so only its size counts.
    """
    stamps = []
    for path in paths:
        try:
            info = path.stat()
        except OSError:
            continue
        empty_wal = info.st_size == 0 and path.name.endswith("-wal")
        stamps.append((str(path), 0 if empty_wal else info.st_mtime_ns, info.st_size))
    stamps.sort()
    return tuple(stamps)


class AdapterError(Exception):
    """Raised when a source's storage exists but cannot be read."""

    def __init__(self, source_id: str, message: str) -> None:
        super().__init__(f"[{source_id}] {message}")
        self.source_id = source_id
