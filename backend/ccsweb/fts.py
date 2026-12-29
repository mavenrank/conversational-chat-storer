"""Full-text search over every backed-up chat, with sqlite FTS5 trigrams.

The index is built from CCS's own backups (``~/.ccsweb/archive``), never from
the machines that recorded the chats, so searching other laptops' history
costs them nothing. It lives in ``~/.ccsweb/search.sqlite`` and is rebuilt per
chat when the backup's content hash changes.

One row per turn and part (``prompt``, ``answer``, ``work``): prompts and
answers in full, the work as one line per step (commands, paths, queries,
agent tasks, narration). Thinking and tool output are left out; they are
large and rarely what a person searches for.

The trigram tokenizer (the same T3 Code uses) matches any substring of three
or more characters, case-insensitively, so ``ccs-web`` and ``index.py`` work
without word rules. Shorter queries fall back to titles.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ccsweb import quiet
from ccsweb.models import SessionDetail
from ccsweb.turns import build_turns

logger = logging.getLogger(__name__)

SCHEMA = 1
#: Each part is capped so one enormous answer cannot bloat the index.
MAX_PART_CHARS = 40_000
#: Markers around matches in snippets; the browser turns them into highlights.
HIT_START, HIT_END = "\x02", "\x03"


@dataclass(frozen=True)
class Hit:
    chat: str
    turn: int
    part: str
    snippet: str
    rank: float


def _block(session: SessionDetail, ref: str):
    message, _, block = ref.partition(".")
    try:
        return session.messages[int(message)].blocks[int(block)]
    except (ValueError, IndexError):
        return None


def _step_line(session: SessionDetail, step) -> str:
    if step.kind == "narration":
        block = _block(session, step.ref)
        return getattr(block, "text", "") if block is not None else ""
    if step.kind == "event":
        return " ".join(filter(None, [step.title, step.text[:500]]))
    if step.kind != "tool":
        return ""
    block = _block(session, step.ref)
    if block is None or getattr(block, "kind", "") != "tool_use":
        return ""
    detail = block.detail
    bits = [block.name]
    for field in ("command", "path", "query", "description", "prompt"):
        value = getattr(detail, field, None)
        if isinstance(value, str) and value:
            bits.append(value[:600])
    return " ".join(bits)


def documents(session: SessionDetail) -> list[tuple[int, str, str]]:
    """``(turn, part, text)`` rows for one chat."""
    rows: list[tuple[int, str, str]] = []
    for turn in build_turns(session):
        if turn.prompt_ref is not None and turn.prompt_ref < len(session.messages):
            prompt = session.messages[turn.prompt_ref].text
        else:
            prompt = turn.prompt
        answer = "\n".join(getattr(_block(session, ref), "text", "") or "" for ref in turn.answer)
        work = "\n".join(filter(None, (_step_line(session, s) for s in turn.steps)))
        for part, text in (("prompt", prompt), ("answer", answer), ("work", work)):
            text = text.strip()
            if text:
                rows.append((turn.index, part, text[:MAX_PART_CHARS]))
    return rows


def fts_query(text: str) -> str:
    """The query as one literal phrase, so punctuation never means syntax."""
    return '"' + text.replace('"', '""') + '"'


class SearchIndex:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.ready = False
        #: Chats indexed so far and in total, for the page's progress line.
        self.progress = (0, 0)
        self._conn = self._open()

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=5)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA:
            conn.executescript(
                """
                DROP TABLE IF EXISTS fts;
                DROP TABLE IF EXISTS indexed;
                """
            )
        conn.executescript(
            f"""
            CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(
                text, chat UNINDEXED, turn UNINDEXED, part UNINDEXED,
                tokenize = 'trigram case_sensitive 0'
            );
            CREATE TABLE IF NOT EXISTS indexed (chat TEXT PRIMARY KEY, hash TEXT NOT NULL);
            PRAGMA user_version = {SCHEMA};
            """
        )
        conn.commit()
        return conn

    # -- writing ------------------------------------------------------------

    def indexed(self) -> dict[str, str]:
        with self._lock:
            return dict(self._conn.execute("SELECT chat, hash FROM indexed"))

    def put(self, chat: str, content_hash: str, rows: list[tuple[int, str, str]]) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM fts WHERE chat = ?", (chat,))
            self._conn.executemany(
                "INSERT INTO fts (text, chat, turn, part) VALUES (?, ?, ?, ?)",
                [(text, chat, turn, part) for turn, part, text in rows],
            )
            self._conn.execute(
                "INSERT OR REPLACE INTO indexed (chat, hash) VALUES (?, ?)", (chat, content_hash)
            )
            self._conn.commit()

    def drop(self, chats: list[str]) -> None:
        with self._lock:
            for chat in chats:
                self._conn.execute("DELETE FROM fts WHERE chat = ?", (chat,))
                self._conn.execute("DELETE FROM indexed WHERE chat = ?", (chat,))
            self._conn.commit()

    def sync(
        self,
        entries: dict[str, str],
        load: Callable[[str], SessionDetail | None],
        pause: float = 0.005,
        held: set[str] | None = None,
    ) -> int:
        """Index chats whose backup changed; ``entries`` maps chat id to content hash.

        ``held`` chats (private ones) are neither indexed nor dropped: what is
        already there stays, unsearchable, until it is purged on purpose.
        """
        held = held or set()
        entries = {chat: digest for chat, digest in entries.items() if chat not in held}
        have = self.indexed()
        stale = [chat for chat, digest in entries.items() if have.get(chat) != digest]
        gone = [chat for chat in have if chat not in entries and chat not in held]
        if gone:
            self.drop(gone)
        done = len(entries) - len(stale)
        self.progress = (done, len(entries))
        for chat in stale:
            if self._stop.is_set():
                break
            session = load(chat)
            if session is not None:
                try:
                    self.put(chat, entries[chat], documents(session))
                except Exception:  # noqa: BLE001 - one odd chat must not stop the rest
                    logger.exception("Could not index %s", chat)
            done += 1
            self.progress = (done, len(entries))
            # Indexing runs beside everything else; give the CPU back often.
            self._stop.wait(pause)
        self.ready = True
        return len(stale)

    def start(
        self,
        entries: Callable[[], dict[str, str]],
        load,
        ready: threading.Event,
        held: Callable[[], set[str]] | None = None,
    ) -> None:
        def loop() -> None:
            ready.wait()
            while not self._stop.is_set():
                if not quiet.wait_until_idle(self._stop, "search indexing"):
                    return
                try:
                    started = time.monotonic()
                    with quiet.heavy:
                        done = self.sync(entries(), load, held=held() if held else None)
                    took = time.monotonic() - started
                    if done:
                        logger.info("Indexed %d chats for search in %.0f s", done, took)
                except Exception:  # noqa: BLE001 - search is optional; try again later
                    logger.exception("Search indexing failed")
                self._wake.wait(300)
                self._wake.clear()

        threading.Thread(target=loop, name="ccs-search-index", daemon=True).start()

    def poke(self) -> None:
        """Backups changed: index them now rather than at the next sweep."""
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    # -- reading ------------------------------------------------------------

    def size_bytes(self) -> int:
        """The database and its write-ahead log."""
        total = 0
        for suffix in ("", "-wal"):
            path = self.path.with_name(self.path.name + suffix)
            if path.is_file():
                total += path.stat().st_size
        return total

    def search(
        self,
        text: str,
        *,
        chat: str | None = None,
        limit: int = 300,
    ) -> list[Hit]:
        text = text.strip()
        if len(text) < 3:
            return []
        sql = (
            "SELECT chat, turn, part, snippet(fts, 0, ?, ?, '…', 64), rank"
            " FROM fts WHERE fts MATCH ?"
        )
        args: list = [HIT_START, HIT_END, fts_query(text)]
        if chat:
            sql += " AND chat = ?"
            args.append(chat)
        sql += " ORDER BY rank LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [Hit(c, int(t), p, s, float(r)) for c, t, p, s, r in rows]
