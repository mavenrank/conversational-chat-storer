"""Which app started a chat, and whether a person was typing in it.

Each tool records its caller in its own way. Claude Code writes ``entrypoint``
on every record: ``cli`` and ``claude-desktop`` (or ``t3-code``) for people,
``sdk-cli`` for ``claude -p`` and ``sdk-ts``/``sdk-py`` for the Agent SDK. Codex
writes ``originator`` in the session header and thread index: the desktop app,
the TUI and T3 Code for people, ``codex_exec`` (with ``source: exec``) for
scripts, and an app's own name when it drives Codex through the app server.
"""

from __future__ import annotations

import re

#: Codex originators that are chat apps a person types into.
_CODEX_INTERACTIVE = {
    "Codex Desktop",
    "codex_work_desktop",
    "codex-tui",
    "codex_cli_rs",
    "codex_vscode",
    "T3 Code",
    "t3code_desktop",
}


def is_automated(source: str, client: str, codex_source: object = None) -> bool:
    if source == "claude":
        return client.startswith("sdk")
    if source == "codex":
        if codex_source == "exec" or client == "codex_exec":
            return True
        # Older threads predate the originator column; assume a person.
        return bool(client) and client not in _CODEX_INTERACTIVE
    return False


#: Cadence (the user's learning app) drives Codex through the app server and
#: gives each job its own working folder: ``<repo>/.cadence/<job>-runtime``.
_CADENCE = re.compile(r"^(?P<repo>.*?)[\\/]\.cadence[\\/](?P<job>[^\\/]+?)(?:-runtime)?[\\/]*$")


def cadence_job(cwd: str) -> tuple[str, str] | None:
    """``(repo, job)`` for a Cadence runtime folder, e.g. ``("C:/.../cadence", "comparison")``."""
    match = _CADENCE.match(cwd)
    if not match:
        return None
    return match["repo"], match["job"].replace("-", " ")


def describe(source: str, client: str, cwd: str = "") -> str:
    """Short name for what started an automated chat, e.g. ``Cadence comparison``."""
    if job := cadence_job(cwd):
        return f"Cadence {job[1]}"
    if source == "claude":
        return {"sdk-cli": "claude -p", "sdk-ts": "Agent SDK", "sdk-py": "Agent SDK"}.get(
            client, client
        )
    return {"codex_exec": "codex exec", "cadence_tutor": "Cadence"}.get(client, client)
