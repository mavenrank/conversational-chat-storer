"""Fault-tolerant JSON and JSONL reading.

Chat stores are written by live processes, so a transcript can be mid-write,
truncated or contain a corrupt line. A single bad record must never take down a
listing, so every helper here degrades instead of raising.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any

import zstandard


def open_text(path: Path) -> IO[str]:
    """Open a text log, transparently decompressing ``*.zst`` archives.

    Codex compresses older rollouts to ``rollout-*.jsonl.zst``; callers read them
    exactly like the plain files they replaced.
    """
    if path.suffix == ".zst":
        raw = path.open("rb")
        try:
            stream = zstandard.ZstdDecompressor().stream_reader(raw, closefd=True)
        except Exception:
            raw.close()
            raise OSError(f"unreadable zstd file: {path}") from None
        return io.TextIOWrapper(stream, encoding="utf-8", errors="replace")
    return path.open("r", encoding="utf-8", errors="replace")


class AppendedLines:
    """The complete lines of a binary file from ``offset`` on, read one at a time.

    For transcripts read from where the last read stopped. Streaming keeps memory
    flat: reading the rest in one go held a 200 MB transcript twice over (the
    bytes and their split lines). Once iterated, :attr:`end` is the offset just
    past the last complete line and :attr:`rest` the line still being written.
    """

    def __init__(self, handle: IO[bytes], offset: int) -> None:
        self._handle = handle
        handle.seek(offset)
        self.end = offset
        self.rest = b""

    def __iter__(self) -> Iterator[bytes]:
        for raw in self._handle:
            if not raw.endswith(b"\n"):
                self.rest = raw
                return
            self.end += len(raw)
            yield raw


def read_json(path: Path) -> Any:
    """Parse a JSON file, returning ``None`` on any read or parse failure."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    """Yield each well-formed JSON object from a JSONL file.

    Malformed lines are skipped rather than raising, which matters for the last
    line of a transcript that is still being appended to.
    """
    try:
        handle = open_text(path)
    except OSError:
        return

    with handle:
        try:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    yield record
        except (OSError, zstandard.ZstdError):
            # A truncated or corrupt archive ends the stream; keep what was read.
            return
