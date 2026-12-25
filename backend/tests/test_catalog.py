import json

import pytest
import zstandard

from ccsweb.models import Usage
from ccsweb.pricing import catalog
from ccsweb.pricing.catalog import PriceCatalog, PriceStore, Rate, price_with


def test_litellm_tiers_and_one_hour_cache_writes():
    cat = catalog.catalog()
    haiku = cat.rates("claude-haiku-5-5", "anthropic")[0]
    assert haiku.source == "LiteLLM claude-haiku-5-5"
    assert (haiku.input, haiku.output, haiku.cache_write_1h) == (0.1, 0.5, 0.2)
    assert haiku.threshold == 100_000 and haiku.long["input"] == 0.5
    big = Usage(input_tokens=150_000)
    assert price_with(cat, "claude-haiku-5-5", "anthropic", big, True) == pytest.approx(0.075)
    assert price_with(cat, "claude-haiku-5-5", "anthropic", big, False) == pytest.approx(0.015)


def test_gateways_prefer_their_own_list_entry():
    rate = catalog.catalog().rates("claude-opus-5-5", "github-copilot")[0]
    assert rate.source == "models.dev github-copilot"


def test_a_missing_field_falls_through_to_the_next_source():
    usage = Usage(input_tokens=10, cache_write_1h_tokens=10)
    no_1h = Rate(input=1, output=1, source="a")
    assert no_1h.price(usage) is None
    cat = PriceCatalog({}, {})
    cat._found[("m", "")] = [no_1h, Rate(input=1, output=1, cache_write_1h=2, source="b")]
    assert price_with(cat, "m", None, usage, True) == pytest.approx(30 / 1_000_000)


def test_retired_models_are_priced_from_older_copies(tmp_path):
    store = PriceStore(tmp_path)

    def put(name: str, date: str, data: dict) -> None:
        folder = tmp_path / name
        folder.mkdir(exist_ok=True)
        raw = json.dumps(data).encode()
        (folder / f"{date}.json.zst").write_bytes(zstandard.ZstdCompressor().compress(raw))

    old = {"openai": {"models": {"gpt-old": {"cost": {"input": 3, "output": 6}}}}}
    put("models.dev", "2026-01-01", old)
    put("models.dev", "2026-02-01", {"openai": {"models": {}}})
    put("litellm", "2026-02-01", {})
    cat = store.load()
    assert cat.version == "2026-02-01"
    usage = Usage(input_tokens=1_000_000)
    assert price_with(cat, "gpt-old", "openai", usage, True) == 3.0
