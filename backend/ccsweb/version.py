"""CCS's version. ``VERSION.txt`` at the repository root is the one place it is written.

Everything that shows it reads it from there: ``/health``, the ``X-CCS-Version``
header other machines read, the machines page, the start-up log line, and the
package metadata (``[tool.hatch.version]`` in ``backend/pyproject.toml``).
``frontend/package.json`` mirrors it, and a test keeps the two equal.
See AGENTS.md for when to bump it.
"""

from __future__ import annotations

from functools import cache
from importlib import metadata
from pathlib import Path

VERSION_FILE = Path(__file__).resolve().parents[2] / "VERSION.txt"


@cache
def version() -> str:
    """This checkout's version, e.g. ``0.6.0``."""
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    try:
        return metadata.version("ccsweb")  # installed without the checkout
    except metadata.PackageNotFoundError:
        return "0.0.0"
