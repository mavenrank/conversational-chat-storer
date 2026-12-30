"""Chats CCS must never touch: the fleet's own threads.

A fleet chat can quote decrypted fleet facts, so the fleet keeps it (encrypted)
and CCS leaves it out completely: it is not indexed, listed, served to other
machines, backed up or searched. A chat is private when:

* its folder matches one of ``cwd_patterns`` (by default anything under
  ``Documents/fleet*``, on any machine and any home path);
* it belongs to a T3 Code thread in one of ``t3_projects``, or to a thread
  listed in ``t3_threads``, or descends from such a thread;
* or its parent chat is private (a subagent inherits its parent's privacy).

The rules live in ``~/.ccsweb/private.json`` so the fleet tool can update them::

    {"cwd_patterns": ["*/documents/fleet*"],
     "t3_projects": ["fleet", "fleet-tools"],
     "t3_threads": ["mcp:..."]}

A key left out keeps its default. Patterns are shell-style, matched against the
lower-cased folder with ``/`` separators.

The fleet tool also writes ``~/.config/fleet/private-threads.txt``: one T3
thread id or provider session id per line, the full set including children on
other machines. Those ids count as ``t3_threads`` and also hide any chat whose
own id matches, on whichever machine it was found. A missing file is fine.

Copies archived before this existed are left in place, hidden, until the fleet
has imported them; ``purge`` is a separate, later step.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from pathlib import Path

from ccsweb.models import SessionSummary
from ccsweb.sources.t3state import T3Snapshot, T3State

logger = logging.getLogger(__name__)

DEFAULT_CWD_PATTERNS = ("*/documents/fleet*",)
DEFAULT_T3_PROJECTS = ("fleet", "fleet-tools")


@dataclass(frozen=True)
class Rules:
    cwd_patterns: tuple[str, ...] = DEFAULT_CWD_PATTERNS
    t3_projects: frozenset[str] = frozenset(DEFAULT_T3_PROJECTS)
    t3_threads: frozenset[str] = frozenset()


def _norm(path: str) -> str:
    return path.replace("\\", "/").rstrip("/").lower()


def default_fleet_ids_path() -> Path:
    return Path.home() / ".config" / "fleet" / "private-threads.txt"


def _id_forms(chat_id: str) -> tuple[str, ...]:
    """``@dev/codex:abc`` -> (``codex:abc``, ``abc``): how a pinned id can name a chat."""
    local = chat_id.split("/", 1)[1] if chat_id.startswith("@") and "/" in chat_id else chat_id
    bare = local.split(":", 1)[1] if ":" in local else local
    return (local, bare)


@dataclass
class _IdsFile:
    """An ids-only file, one id per line, re-read when it changes."""

    path: Path | None
    _ids: frozenset[str] = frozenset()
    _stamp: tuple | None = None

    def ids(self) -> frozenset[str]:
        if self.path is None:
            return frozenset()
        try:
            info = self.path.stat()
            stamp = (info.st_mtime_ns, info.st_size)
        except OSError:
            stamp = None
        if stamp != self._stamp:
            ids: frozenset[str] = frozenset()
            if stamp is not None:
                try:
                    text = self.path.read_text(encoding="utf-8")
                except OSError:
                    # Mid-rewrite or unreadable: keep the last good set rather than none.
                    return self._ids
                ids = frozenset(line.strip() for line in text.splitlines() if line.strip())
            self._stamp, self._ids = stamp, ids
        return self._ids


@dataclass
class Privacy:
    path: Path | None
    fleet_ids: Path | None = None
    _rules: Rules = field(default_factory=Rules)
    _stamp: tuple | None = None
    _extra: _IdsFile | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def rules(self) -> Rules:
        """The current rules, re-read when either file changes."""
        with self._lock:
            if self.path is not None:
                try:
                    info = self.path.stat()
                    stamp = (info.st_mtime_ns, info.st_size)
                except OSError:
                    stamp = None
                if stamp != self._stamp:
                    self._stamp = stamp
                    self._rules = _read(self.path) if stamp else Rules()
            if self._extra is None or self._extra.path != self.fleet_ids:
                self._extra = _IdsFile(self.fleet_ids)
            extra = self._extra.ids()
            if not extra:
                return self._rules
            return replace(self._rules, t3_threads=self._rules.t3_threads | extra)

    def thread_private(self, thread_id: str, snapshot: T3Snapshot, rules: Rules) -> bool:
        seen: set[str] = set()
        current = snapshot.threads.get(thread_id)
        while current is not None and current.id not in seen:
            seen.add(current.id)
            if current.id in rules.t3_threads or current.project.lower() in rules.t3_projects:
                return True
            current = snapshot.threads.get(current.parent or current.root or "")
        return thread_id in rules.t3_threads

    def is_private(self, row: SessionSummary, snapshot: T3Snapshot | None = None) -> bool:
        return bool(self.private_ids([row], snapshot))

    def private_ids(
        self, rows: Iterable[SessionSummary], snapshot: T3Snapshot | None = None
    ) -> set[str]:
        """Ids among ``rows`` that are private, subagents of private chats included."""
        rules = self.rules()
        rows = list(rows)
        hidden: set[str] = set()
        for row in rows:
            if rules.t3_threads and any(f in rules.t3_threads for f in _id_forms(row.id)):
                hidden.add(row.id)
                continue
            folders = [row.cwd, row.project.path if row.project else ""]
            if any(
                fnmatchcase(_norm(folder), pattern)
                for folder in folders
                if folder
                for pattern in rules.cwd_patterns
            ):
                hidden.add(row.id)
                continue
            if snapshot is not None and not row.device:
                thread = snapshot.by_chat.get(row.id)
                if thread and self.thread_private(thread, snapshot, rules):
                    hidden.add(row.id)
        # Subagents and forks follow their parent, however deep.
        changed = True
        while changed:
            changed = False
            for row in rows:
                parent = row.parent_session_id or row.fork_of
                if row.id not in hidden and parent and parent in hidden:
                    hidden.add(row.id)
                    changed = True
        return hidden


class PrivacyWatch:
    """Every few seconds: did anything make a chat private? Then say so at once.

    Listings, the sync feed and single chats all ask :class:`Privacy` as they go
    out, but answers built earlier are reused until the index changes, and the
    sync feed only looks again when it does. So when a rule file changes, or T3
    Code moves a known thread into a private project (:meth:`T3State.check_privacy`),
    ``on_change`` (the index's ``touch``) makes every one of them look again.
    Costs a few stat calls per look, plus about 10-20 KB read when T3 Code wrote.
    """

    def __init__(
        self,
        privacy: Privacy,
        t3: T3State | None,
        on_change: Callable[[], None],
        interval: float | None = None,
    ) -> None:
        self.privacy = privacy
        self.t3 = t3
        self.on_change = on_change
        self.interval = (
            interval if interval is not None else (t3.privacy_seconds if t3 is not None else 5.0)
        )
        self._rules: Rules | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check(self) -> bool:
        """Look once; returns whether something may have turned private."""
        rules = self.privacy.rules()
        changed = self._rules is not None and rules != self._rules
        self._rules = rules
        # T3State calls its own on_change (the same touch) when a thread moved.
        moved = self.t3.check_privacy(rules.t3_projects) if self.t3 is not None else False
        if changed:
            self.on_change()
        return changed or moved

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.check()
            except Exception:  # noqa: BLE001 - keep watching
                logger.exception("Privacy check failed")

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self.check()
        self._thread = threading.Thread(target=self._loop, name="ccs-privacy", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None


def _read(path: Path) -> Rules:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # Fail closed on the defaults rather than open: the defaults still hide fleet folders.
        logger.warning("Could not read %s; using the default private rules", path)
        return Rules()
    if not isinstance(data, dict):
        return Rules()

    def strings(key: str, default: Iterable[str]) -> list[str]:
        value = data.get(key)
        if not isinstance(value, list):
            return list(default)
        return [str(v).strip() for v in value if str(v).strip()]

    return Rules(
        cwd_patterns=tuple(_norm(p) for p in strings("cwd_patterns", DEFAULT_CWD_PATTERNS)),
        t3_projects=frozenset(p.lower() for p in strings("t3_projects", DEFAULT_T3_PROJECTS)),
        t3_threads=frozenset(strings("t3_threads", ())),
    )
