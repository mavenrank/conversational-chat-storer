"""Tests price against a small, fixed extract of the real public price lists."""

import json
import os
from pathlib import Path

import pytest

from ccsweb.pricing import catalog

FIXTURES = Path(__file__).parent / "fixtures" / "prices"

# Background work waits while the machine is busy (ccsweb.quiet); a busy test
# machine must not make the tests wait for it.
os.environ["CCSWEB_NEVER_PAUSE"] = "1"


def fixture_catalog() -> catalog.PriceCatalog:
    def read(name: str) -> dict:
        return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))

    return catalog.PriceCatalog(
        read("models.dev"), read("litellm"), {"models.dev": "2026-12-23", "litellm": "2026-12-23"}
    )


@pytest.fixture(autouse=True)
def prices():
    catalog.set_catalog(fixture_catalog())
    yield
    catalog.set_catalog(fixture_catalog())
