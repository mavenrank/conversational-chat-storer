"""Read-only link to Delta, the user's project manager across laptops.

Delta knows the code (which repo, branch and machine, whether it is pushed);
CCS knows the chats. Delta publishes its projects with their folders on every
machine, and CCS files each chat under the project whose folder holds the
chat's working directory. Delta then reads the per-project totals back from
``/api/activity/by-project``, so both apps show counts from the same match.

Delta's API (``127.0.0.1:8765/api/projects``) only runs while its window is
open, so when it is down CCS runs ``delta projects --json`` instead (at most
every 10 minutes), and keeps the last good copy on disk. Neither app writes to
the other's data. Delta's list can hold private folders, so it never leaves
this machine: the endpoints that use it answer only local callers.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

logger = logging.getLogger(__name__)

PROJECTS_URL = "http://127.0.0.1:8765/api/projects"
_DRIVE_OR_UNC = re.compile(r"^[A-Za-z]:/|^//")


def normalise(path: str) -> str:
    """Delta's rule: forward slashes, no trailing slash, Windows paths casefolded."""
    p = path.replace("\\", "/").rstrip("/")
    if _DRIVE_OR_UNC.match(p):
        p = p.casefold()
    return p


def machine_name(device: str | None, local: str) -> str:
    """CCS calls this machine ``None`` and peers by name; Delta uses lowercase names."""
    return (device or local).lower().removesuffix(".local")


@dataclass(frozen=True)
class Match:
    project: dict
    root: dict


class DeltaLink:
    """Delta's project list, kept fresh in the background and matched by folder."""

    poll_seconds = 30.0
    cli_gap_seconds = 600.0

    def __init__(self, cache_path: Path, url: str = PROJECTS_URL) -> None:
        self.cache_path = cache_path
        self.url = url
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._data: dict | None = None
        self._etag: str | None = None
        self._roots: dict[str, list[tuple[str, dict, dict]]] = {}
        self._last_cli = float("-inf")
        #: ``"api"``, ``"cli"``, ``"cache"`` or ``None`` when Delta was never reached.
        self.origin: str | None = None
        #: Called when the project list changed, so listings can be rebuilt.
        self.on_change = None
        self._load_cache()

    # -- data ---------------------------------------------------------------

    @property
    def available(self) -> bool:
        return self._data is not None

    @property
    def etag(self) -> str | None:
        return self._etag

    @property
    def local_machine(self) -> str:
        return (self._data or {}).get("machine") or ""

    def projects(self) -> dict[str, dict]:
        with self._lock:
            return {p["id"]: p for p in (self._data or {}).get("projects", [])}

    def match(self, device: str | None, cwd: str) -> Match | None:
        """The project whose folder is the longest prefix of ``cwd`` on that machine."""
        if not cwd or not self._data:
            return None
        machine = machine_name(device, self.local_machine)
        path = normalise(cwd)
        with self._lock:
            roots = self._roots.get(machine, [])
        for norm, project, root in roots:  # longest first
            if path == norm or path.startswith(norm + "/"):
                return Match(project, root)
        return None

    def _install(self, data: dict, etag: str | None, origin: str) -> bool:
        if data.get("app") != "delta" or not isinstance(data.get("projects"), list):
            raise ValueError("not a Delta project list")
        roots: dict[str, list[tuple[str, dict, dict]]] = {}
        for project in data["projects"]:
            for root in project.get("roots") or []:
                norm = root.get("norm") or normalise(root.get("path") or "")
                if norm:
                    roots.setdefault(str(root.get("machine", "")).lower(), []).append(
                        (norm, project, root)
                    )
        for entries in roots.values():
            entries.sort(key=lambda entry: len(entry[0]), reverse=True)
        with self._lock:
            changed = data.get("projects") != (self._data or {}).get("projects")
            self._data, self._etag, self._roots, self.origin = data, etag, roots, origin
        return changed

    def _load_cache(self) -> None:
        try:
            saved = json.loads(self.cache_path.read_text(encoding="utf-8"))
            self._install(saved["data"], saved.get("etag"), "cache")
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save_cache(self) -> None:
        with self._lock:
            payload = {"etag": self._etag, "data": self._data}
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.cache_path.with_suffix(".tmp")
            temp.write_text(json.dumps(payload), encoding="utf-8")
            temp.replace(self.cache_path)
        except OSError:
            logger.warning("Could not save Delta's project list", exc_info=True)

    # -- fetching -----------------------------------------------------------

    def _from_api(self) -> bool | None:
        """True/False if the API answered (changed or not); None if it is down."""
        headers = {"Accept": "application/json"}
        if self._etag and self.origin == "api":
            headers["If-None-Match"] = self._etag
        try:
            request = urllib.request.Request(self.url, headers=headers)
            with urllib.request.urlopen(request, timeout=2) as response:
                body = json.loads(response.read())
                etag = response.headers.get("ETag")
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return False
            return None
        except (OSError, ValueError):
            return None
        return self._install(body, etag, "api")

    def _from_cli(self) -> bool | None:
        if monotonic() - self._last_cli < self.cli_gap_seconds:
            return None
        self._last_cli = monotonic()
        delta = shutil.which("delta")
        if not delta:
            return None
        try:
            done = subprocess.run(
                [delta, "projects", "--json"],
                capture_output=True,
                timeout=30,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return self._install(json.loads(done.stdout), None, "cli")
        except (OSError, subprocess.SubprocessError, ValueError):
            logger.info("Delta's CLI did not return a project list", exc_info=True)
            return None

    def refresh(self) -> bool:
        """Fetch from the API, else the CLI. Returns True when the list changed."""
        changed = self._from_api()
        if changed is None:
            changed = self._from_cli()
        if changed:
            self._save_cache()
            if self.on_change:
                self.on_change()
        return bool(changed)

    def start(self) -> None:
        threading.Thread(target=self._loop, name="ccs-delta", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.refresh()
            except Exception:  # noqa: BLE001 - Delta is optional; keep the last copy
                logger.exception("Reading Delta's projects failed")
            self._stop.wait(self.poll_seconds)


def chat_url(base: str, session_id: str) -> str:
    from urllib.parse import quote

    return f"{base.rstrip('/')}/chat/{quote(session_id, safe='')}"


def activity(link: DeltaLink, sessions, base_url: str, recent: int = 5) -> dict:
    """Per-project chat totals for Delta, keyed by Delta's project id."""
    projects: dict[str, dict] = {}
    unmatched = 0
    for summary in sessions:  # newest first
        found = link.match(summary.device, summary.cwd)
        if not found:
            unmatched += 1
            continue
        entry = projects.setdefault(
            found.project["id"],
            {
                "chat_count": 0,
                "last_chat_at": None,
                "automated_count": 0,
                "sources": {},
                "clients": {},
                "machines": {},
                "recent": [],
            },
        )
        machine = machine_name(summary.device, link.local_machine)
        updated = summary.updated_at.isoformat() if summary.updated_at else None
        entry["chat_count"] += 1
        entry["automated_count"] += int(summary.is_automated)
        if updated and (entry["last_chat_at"] is None or updated > entry["last_chat_at"]):
            entry["last_chat_at"] = updated
        for key, value in (
            ("sources", summary.source),
            ("clients", summary.client or "unknown"),
            ("machines", machine),
        ):
            entry[key][value] = entry[key].get(value, 0) + 1
        if len(entry["recent"]) < recent:
            entry["recent"].append(
                {
                    "id": summary.id,
                    "title": summary.title,
                    "source": summary.source,
                    "client": summary.client,
                    "device": machine,
                    "updated_at": updated,
                    "url": chat_url(base_url, summary.id),
                }
            )
    return {"delta_etag": link.etag, "unmatched_count": unmatched, "projects": projects}


def matches(link: DeltaLink, sessions) -> dict:
    """What the CCS UI needs to badge chats: projects, and each chat's project and folder."""
    by_session = {}
    for summary in sessions:
        found = link.match(summary.device, summary.cwd)
        if found:
            root = found.root
            by_session[summary.id] = {
                "project": found.project["id"],
                "git": bool(root.get("git")),
                "branch": root.get("branch"),
                "dirty": root.get("dirty") or 0,
                "ahead": root.get("ahead") or 0,
                "behind": root.get("behind") or 0,
            }
    return {
        "available": link.available,
        "origin": link.origin,
        "projects": {
            pid: {
                "name": p.get("name") or pid,
                "status": p.get("status"),
                "url": p.get("url"),
                "flags": p.get("flags") or [],
            }
            for pid, p in link.projects().items()
        },
        "sessions": by_session,
    }


def activity_by_folder(link: DeltaLink, sessions, base_url: str) -> list[dict]:
    """Chats grouped by machine and exact working folder, newest folder first."""
    folders: dict[tuple[str, str], dict] = {}
    for summary in sessions:  # newest first
        if not summary.cwd:
            continue
        machine = machine_name(summary.device, link.local_machine or "fjora")
        key = (machine, normalise(summary.cwd))
        entry = folders.get(key)
        updated = summary.updated_at.isoformat() if summary.updated_at else None
        if entry is None:
            entry = folders[key] = {
                "machine": machine,
                "cwd": summary.cwd,
                "norm": key[1],
                "chat_count": 0,
                "automated_count": 0,
                "last_chat_at": updated,
                "last_chat": {
                    "id": summary.id,
                    "title": summary.title,
                    "url": chat_url(base_url, summary.id),
                },
                "sources": {},
                "clients": {},
            }
        entry["chat_count"] += 1
        entry["automated_count"] += int(summary.is_automated)
        for field, value in (("sources", summary.source), ("clients", summary.client or "unknown")):
            entry[field][value] = entry[field].get(value, 0) + 1
    return list(folders.values())
