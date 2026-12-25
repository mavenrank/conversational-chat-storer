"""Hand the fleet's chats over to the fleet, then remove every copy CCS keeps.

Three commands, run with the server stopped:

``ccsweb fleet-export --to DIR``
    Writes each private chat CCS holds (see ``ccsweb.private``) to its own
    sub-folder of DIR in the fleet's ``chats import`` format: ``meta.txt``,
    ``chat.json`` (the archived transcript, as CCS holds it) and
    ``summary.json``. DIR is created owner-only and must not exist yet.

``ccsweb purge-private [--apply]``
    Lists, then with ``--apply`` deletes, every CCS copy of those chats: the
    archive files and ``index.json`` entries, the weekly manifests, the search
    text, the listing cache, and the Codex scan and cost caches. SQLite files
    are rewritten (secure delete, VACUUM, WAL truncated) so the text does not
    survive in free pages. Provider originals (``~/.claude``, ``~/.codex``,
    OpenCode's database) are never touched.

``ccsweb fleet-shred DIR``
    Overwrites and deletes a folder written by ``fleet-export``.

Output is counts only: no titles, folders or chat text.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ccsweb.models import SessionSummary
from ccsweb.private import Privacy, default_fleet_ids_path

MARKER = ".ccs-fleet-export"
SESSION_RE = re.compile(r"^[A-Za-z0-9:._-]{1,120}$")
PEER_PREFIX = "@"


def _local_id(chat_id: str) -> str:
    """``@dev/codex:abc`` -> ``codex:abc``."""
    if chat_id.startswith(PEER_PREFIX) and "/" in chat_id:
        return chat_id.split("/", 1)[1]
    return chat_id


def _bare_id(chat_id: str) -> str:
    """The provider's own session id: ``@dev/codex:abc`` -> ``abc``."""
    local = _local_id(chat_id)
    return local.split(":", 1)[1] if ":" in local else local


def _forms(chat_id: str) -> tuple[str, str]:
    return (_local_id(chat_id), _bare_id(chat_id))


def _ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


@dataclass
class Holdings:
    """Every private chat this instance stores, and where."""

    home: Path
    summaries: dict[str, SessionSummary] = field(default_factory=dict)
    private: set[str] = field(default_factory=set)
    archive: dict[str, dict] = field(default_factory=dict)
    live: set[str] = field(default_factory=set)
    searched: set[str] = field(default_factory=set)
    manifests: dict[str, set[str]] = field(default_factory=dict)
    scans: set[str] = field(default_factory=set)
    costs: set[str] = field(default_factory=set)

    def counts(self) -> dict:
        kinds = collections.Counter()
        for cid in self.private:
            s = self.summaries.get(cid)
            if s is not None:
                origin = s.device or "this machine"
            elif cid.startswith(PEER_PREFIX) and "/" in cid:
                origin = cid[1:].split("/", 1)[0]
            else:
                origin = "this machine"
            source = s.source if s else _local_id(cid).split(":", 1)[0]
            kinds[f"{origin} / {source}"] += 1
        return {
            "private_chats": len(self.private),
            "by_origin_provider": dict(sorted(kinds.items())),
            "archive": len(self.archive),
            "listing_cache": len(self.live),
            "search": len(self.searched),
            "manifests": {name: len(ids) for name, ids in sorted(self.manifests.items())},
            "codex_scan_cache": len(self.scans),
            "cost_cache": len(self.costs),
        }


def _read_entries(path: Path) -> dict[str, dict]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = raw.get("entries", {}) if isinstance(raw, dict) else {}
    return entries if isinstance(entries, dict) else {}


def _summary(raw) -> SessionSummary | None:
    try:
        return SessionSummary.model_validate(raw)
    except ValueError:
        return None


def _snapshot():
    try:
        from ccsweb.sources.t3state import T3State

        return T3State().snapshot()
    except Exception:  # noqa: BLE001 - T3 is optional; folder and id rules still apply
        return None


def survey(home: Path, privacy: Privacy | None = None, snapshot=None) -> Holdings:
    """Read-only: find the private chats this instance stores."""
    privacy = privacy or Privacy(home / "private.json", fleet_ids=default_fleet_ids_path())
    held = Holdings(home)
    index = _read_entries(home / "archive" / "index.json")
    for cid, entry in index.items():
        summary = _summary(entry.get("summary"))
        if summary:
            held.summaries[cid] = summary
    manifest_entries: dict[str, dict[str, dict]] = {}
    for path in sorted((home / "manifests").glob("*.json")):
        entries = _read_entries(path)
        manifest_entries[path.name] = entries
        for cid, entry in entries.items():
            summary = _summary(entry.get("summary"))
            if summary:
                held.summaries.setdefault(cid, summary)
    live: set[str] = set()
    if (home / "index.sqlite").exists():
        with _ro(home / "index.sqlite") as c:
            for cid, data in c.execute("select id, data from sessions"):
                live.add(cid)
                try:
                    held.summaries.setdefault(cid, SessionSummary.model_validate_json(data))
                except ValueError:
                    pass
    searched: set[str] = set()
    if (home / "search.sqlite").exists():
        with _ro(home / "search.sqlite") as c:
            searched = {row[0] for row in c.execute("select chat from indexed")}

    held.private = privacy.private_ids(held.summaries.values(), snapshot)
    # Ids known only from the search index have no summary: match them by pinned id.
    pins = privacy.rules().t3_threads
    held.private |= {cid for cid in searched if any(f in pins for f in _forms(cid))}

    held.archive = {cid: index[cid] for cid in held.private if cid in index}
    held.live = held.private & live
    held.searched = held.private & searched
    held.manifests = {
        name: held.private & set(entries) for name, entries in manifest_entries.items()
    }
    # The Codex scan cache is keyed by this machine's own files, so only local chats count.
    local_bare = {
        _bare_id(cid)
        for cid in held.private
        if not cid.startswith(PEER_PREFIX)
        and (cid not in held.summaries or not held.summaries[cid].device)
    }
    scans = _read_entries(home / "codex-scans.json")
    for path, entry in scans.items():
        sid = _scan_id(path, entry)
        if sid is None:
            continue
        if sid in pins or f"codex:{sid}" in pins:  # known only from the cache itself
            held.private.add(f"codex:{sid}")
            local_bare.add(sid)
        if sid in local_bare:
            held.scans.add(path)
    costs = _read_json(home / "cost-cache.json").get("sessions", {})
    held.costs = {cid for cid in costs if cid in held.private} if isinstance(costs, dict) else set()
    return held


def _scan_id(path: str, entry: dict) -> str | None:
    """The Codex session id a scan-cache entry describes."""
    summary = entry.get("summary") if isinstance(entry, dict) else None
    if isinstance(summary, dict) and summary.get("id"):
        return _bare_id(str(summary["id"]))
    match = re.search(
        r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl", path
    )
    return match.group(1) if match else None


def _read_json(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


# --- export -------------------------------------------------------------------------------------


def _owner_only(path: Path) -> None:
    if os.name == "nt":
        user = os.environ.get("USERNAME", "")
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F"],
            check=True,
            capture_output=True,
        )
    else:
        path.chmod(0o700)


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


def export(held: Holdings, dest: Path, own_name: str, snapshot=None) -> dict:
    """Write the private chats in ``held`` to ``dest`` (fleet ``chats import`` format)."""
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit(f"{dest} is not empty; give a new folder")
    dest.mkdir(parents=True, exist_ok=True)
    _owner_only(dest)
    (dest / MARKER).write_text("written by ccsweb fleet-export\n", encoding="utf-8")
    written = collections.Counter()
    skipped = collections.Counter()
    for cid in sorted(held.private):
        entry = held.archive.get(cid)
        summary = held.summaries.get(cid)
        if entry is None or summary is None:
            skipped["no transcript in CCS (only cached metadata)"] += 1
            continue
        source_file = held.home / "archive" / entry["path"]
        try:
            chat = source_file.read_bytes()
        except OSError:
            skipped["archive file missing"] += 1
            continue
        session = _bare_id(cid)
        if not SESSION_RE.match(session):
            skipped["session id outside [A-Za-z0-9:._-]{1,120}"] += 1
            continue
        origin = (summary.device or own_name).lower()
        provider = summary.source.lower()
        thread = ""
        if snapshot is not None and not summary.device:
            thread = snapshot.by_chat.get(_local_id(cid)) or ""
        folder = dest / re.sub(r"[^A-Za-z0-9._-]", "_", f"{origin}-{provider}-{session}")
        n = 2
        while folder.exists():
            folder = folder.with_name(f"{folder.name}-{n}")
            n += 1
        folder.mkdir()
        meta = [
            f"origin: {origin}",
            f"provider: {provider}",
            f"session: {session}",
            f"title: {_one_line(summary.title)}",
            f"cwd: {_one_line(summary.cwd)}",
            f"first: {_iso(summary.created_at)}",
            f"last: {_iso(summary.updated_at or summary.created_at)}",
            f"thread: {thread}",
        ]
        (folder / "meta.txt").write_text("\n".join(meta) + "\n", encoding="utf-8")
        (folder / "chat.json").write_bytes(chat)
        (folder / "summary.json").write_text(json.dumps(entry, indent=1), encoding="utf-8")
        written[f"{origin} / {provider}"] += 1
    return {
        "folder": str(dest),
        "exported": sum(written.values()),
        "by_origin_provider": dict(sorted(written.items())),
        "not_exported": dict(skipped),
    }


def shred(dest: Path) -> int:
    """Overwrite and delete a folder written by ``export``; returns files removed."""
    if not (dest / MARKER).exists():
        raise SystemExit(f"{dest} was not written by fleet-export; not touching it")
    removed = 0
    for path in sorted(dest.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_file():
            _overwrite(path)
            path.unlink()
            removed += 1
        elif path.is_dir():
            path.rmdir()
    dest.rmdir()
    return removed


def _overwrite(path: Path) -> None:
    """Best effort: on SSDs and copy-on-write disks the old blocks may survive."""
    try:
        size = path.stat().st_size
        with path.open("r+b") as handle:
            handle.write(secrets.token_bytes(size))
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        pass


# --- purge --------------------------------------------------------------------------------------


def _atomic_json(path: Path, data: dict) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    # Keep the old file's permissions: a fresh file gets the umask (often world-readable).
    try:
        os.chmod(temp, path.stat().st_mode & 0o777)
    except OSError:
        pass
    temp.replace(path)


def _drop_entries(path: Path, ids: set[str], key: str = "entries") -> int:
    raw = _read_json(path)
    entries = raw.get(key)
    if not isinstance(entries, dict):
        return 0
    gone = [k for k in entries if k in ids]
    if not gone:
        return 0
    for k in gone:
        del entries[k]
    _atomic_json(path, raw)
    return len(gone)


def _scrub_sqlite(path: Path, statements: list[tuple[str, tuple]], fts: str | None = None) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA secure_delete=ON")
        for sql, params in statements:
            connection.execute(sql, params)
        if fts:
            connection.execute(f"INSERT INTO {fts}({fts}) VALUES('optimize')")
        connection.commit()
        connection.execute("VACUUM")
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        connection.close()


def purge(held: Holdings) -> dict:
    """Delete every copy listed in ``held``. The server must be stopped."""
    home = held.home
    done: dict[str, int] = {}
    files = 0
    for entry in held.archive.values():
        path = home / "archive" / entry["path"]
        if path.is_file():
            _overwrite(path)
            path.unlink()
            files += 1
    done["archive_files"] = files
    done["archive_index"] = _drop_entries(home / "archive" / "index.json", held.private)
    done["manifest_entries"] = sum(
        _drop_entries(home / "manifests" / name, ids) for name, ids in held.manifests.items() if ids
    )
    # Both databases are vacuumed even with nothing to delete: rows the server dropped
    # earlier can still sit in free pages or old WAL frames.
    if (home / "search.sqlite").exists():
        ids = sorted(held.searched)
        marks = ",".join("?" * len(ids))
        _scrub_sqlite(
            home / "search.sqlite",
            [
                (f"DELETE FROM fts WHERE chat IN ({marks})", tuple(ids)),
                (f"DELETE FROM indexed WHERE chat IN ({marks})", tuple(ids)),
            ]
            if ids
            else [],
            fts="fts",
        )
    done["search_chats"] = len(held.searched)
    if (home / "index.sqlite").exists():
        ids = sorted(held.live)
        marks = ",".join("?" * len(ids))
        _scrub_sqlite(
            home / "index.sqlite",
            [(f"DELETE FROM sessions WHERE id IN ({marks})", tuple(ids))] if ids else [],
        )
    done["listing_cache"] = len(held.live)
    done["codex_scan_cache"] = _drop_entries(home / "codex-scans.json", held.scans)
    done["cost_cache"] = _drop_entries(home / "cost-cache.json", held.costs, key="sessions")
    return done


def server_running(port: int, hosts: list[str]) -> list[str]:
    """Addresses where something answers on ``port``."""
    candidates = {"127.0.0.1", *hosts}
    try:
        candidates.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    found = []
    for host in sorted(candidates):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                found.append(host)
        except OSError:
            continue
    return found


# --- command line -------------------------------------------------------------------------------


def main(argv: list[str]) -> None:
    from ccsweb.config import device_name, get_settings

    parser = argparse.ArgumentParser(prog="ccsweb")
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("fleet-export", help="write private chats in the fleet import format")
    ex.add_argument("--to", required=True, type=Path)
    pg = sub.add_parser(
        "purge-private", help="list (default) or delete CCS copies of private chats"
    )
    pg.add_argument("--apply", action="store_true")
    pg.add_argument("--port", type=int, default=8787)
    pg.add_argument("--host", action="append", default=[], help="also check this address")
    sh = sub.add_parser("fleet-shred", help="overwrite and delete an export folder")
    sh.add_argument("folder", type=Path)
    args = parser.parse_args(argv)

    if args.command == "fleet-shred":
        print(json.dumps({"files_removed": shred(args.folder)}))
        return

    home = get_settings().archive_root.parent
    snapshot = _snapshot()
    privacy = Privacy(home / "private.json", fleet_ids=default_fleet_ids_path())
    held = survey(home, privacy, snapshot)
    if args.command == "fleet-export":
        print(json.dumps(export(held, args.to, device_name(), snapshot), indent=1))
        return
    report = {"found": held.counts()}
    if args.apply:
        running = server_running(args.port, args.host)
        if running:
            raise SystemExit(
                f"CCS still answers on port {args.port} ({', '.join(running)}); stop it first"
            )
        report["deleted"] = purge(held)
        report["after"] = survey(home, privacy, snapshot).counts()
    else:
        report["note"] = "dry run: nothing deleted; add --apply with the server stopped"
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
