"""Model prices from public price lists, so nobody types rates in by hand.

CCS used to keep its own rate table, which went stale the week a new model
shipped. It now reads two lists that are maintained upstream and updated
within days of a release:

* `models.dev <https://models.dev/api.json>`_: per-provider catalogs, including
  gateways (OpenCode Zen and Go, GitHub Copilot, OpenRouter, NVIDIA), with cache
  rates and long-context tiers as absolute prices.
* `LiteLLM <https://github.com/BerriAI/litellm>`_'s
  ``model_prices_and_context_window.json``: per-token prices, including
  Anthropic's 1-hour cache writes and ``*_above_<N>k_tokens`` tiers.

Both are downloaded once a day into ``~/.ccsweb/prices`` as zstd-compressed
copies named by date, written only when the content changed. The dated copies
are a price history: a model that is later retired and dropped from the lists
is still priced from the last copy that had it.

``overrides.json`` (next to this module) holds only what the lists cannot say:
models a subscription includes that the API does not sell, spelling aliases,
and any rate that has to be corrected by hand.

This replaced Modelly, the user's separate price aggregator (see
docs/WORK_IN_PROGRESS.md, "Prices from public lists").
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import zstandard

from ccsweb.models import Usage

logger = logging.getLogger(__name__)

LISTS = {
    "models.dev": "https://models.dev/api.json",
    "litellm": (
        "https://raw.githubusercontent.com/BerriAI/litellm/main/"
        "model_prices_and_context_window.json"
    ),
}

#: How a chat's provider id maps onto each list: (models.dev provider, LiteLLM prefix).
GATEWAYS: dict[str, tuple[str, str | None]] = {
    "opencode": ("opencode", None),
    "opencode-go": ("opencode-go", "opencode_go"),
    "github-copilot": ("github-copilot", "github_copilot"),
    "openrouter": ("openrouter", "openrouter"),
    "nvidia": ("nvidia", "nvidia_nim"),
}
#: Labs searched for a model's own price, in order.
LABS = (
    "openai",
    "anthropic",
    "google",
    "deepseek",
    "minimax",
    "moonshotai",
    "zai",
    "alibaba",
    "xiaomi",
    "xai",
    "mistral",
)
#: LiteLLM prefixes that are a lab's own API (or its cloud) rather than a reseller.
_LAB_PREFIXES = ("vertex_ai", "gemini", "deepseek", "moonshot", "minimax", "xai", "mistral")

_DATE_SUFFIX = re.compile(r"-(?:20\d{6}|\d{4}-\d{2}-\d{2})$")
_FIELDS = ("input", "output", "cache_read", "cache_write", "cache_write_1h")


@dataclass(frozen=True)
class Rate:
    """USD per million tokens. ``None`` means the list does not say."""

    input: float | None
    output: float | None
    cache_read: float | None = None
    cache_write: float | None = None
    cache_write_1h: float | None = None
    #: Requests with more context tokens than this use ``long`` instead.
    threshold: int = 0
    long: dict[str, float | None] | None = None
    free: bool = False
    #: Where the price came from, e.g. ``models.dev opencode-go``.
    source: str = ""

    def price(self, usage: Usage, tiered: bool = True) -> float | None:
        """Cost of one request, or ``None`` if this rate lacks a needed field."""
        if self.free:
            return 0.0
        rates = {k: getattr(self, k) for k in _FIELDS}
        if tiered and self.long and self.threshold and usage.context_tokens > self.threshold:
            rates.update({k: v for k, v in self.long.items() if v is not None})
        amounts = (
            (usage.input_tokens, rates["input"]),
            (usage.cached_tokens, rates["cache_read"]),
            (usage.cache_write_tokens, rates["cache_write"]),
            (usage.cache_write_1h_tokens, rates["cache_write_1h"]),
            (usage.generated_tokens, rates["output"]),
        )
        if any(count > 0 and value is None for count, value in amounts):
            return None
        return sum(count * (value or 0) for count, value in amounts) / 1_000_000


def _from_models_dev(cost: dict, source: str) -> Rate | None:
    if not isinstance(cost, dict) or cost.get("input") is None:
        return None
    tier = next(
        (t for t in cost.get("tiers") or [] if (t.get("tier") or {}).get("type") == "context"),
        None,
    )
    return Rate(
        input=cost.get("input"),
        output=cost.get("output"),
        cache_read=cost.get("cache_read"),
        cache_write=cost.get("cache_write"),
        threshold=int(tier["tier"].get("size") or 0) if tier else 0,
        long={k: tier.get(k) for k in _FIELDS if k in tier} if tier else None,
        free=not cost.get("input") and not cost.get("output"),
        source=source,
    )


_LL_FIELDS = {
    "input": "input_cost_per_token",
    "output": "output_cost_per_token",
    "cache_read": "cache_read_input_token_cost",
    "cache_write": "cache_creation_input_token_cost",
    "cache_write_1h": "cache_creation_input_token_cost_above_1hr",
}
_LL_TIER = re.compile(r"^input_cost_per_token_above_(\d+)k_tokens$")


def _per_million(value) -> float | None:
    return round(value * 1_000_000, 9) if isinstance(value, (int, float)) else None


def _from_litellm(entry: dict, source: str) -> Rate | None:
    if not isinstance(entry, dict) or entry.get("input_cost_per_token") is None:
        return None
    base = {k: _per_million(entry.get(key)) for k, key in _LL_FIELDS.items()}
    tiers = sorted(int(m[1]) for k in entry if (m := _LL_TIER.match(k)))
    long = None
    if tiers:
        suffix = f"_above_{tiers[0]}k_tokens"
        long = {
            k: _per_million(entry.get(key + suffix))
            for k, key in _LL_FIELDS.items()
            if entry.get(key + suffix) is not None
        }
    return Rate(
        **base,
        threshold=tiers[0] * 1000 if tiers else 0,
        long=long,
        free=not base["input"] and not base["output"],
        source=source,
    )


def _from_override(entry: dict) -> Rate:
    """Hand-written rows use the old table's shape: base rates plus multipliers."""
    long = None
    if entry.get("long_context_threshold"):
        i, o = entry.get("long_input_multiplier", 1), entry.get("long_output_multiplier", 1)
        long = {
            "input": entry["input"] * i,
            "output": entry["output"] * o,
            **{k: entry[k] * i for k in ("cache_read", "cache_write") if entry.get(k) is not None},
        }
    return Rate(
        input=entry.get("input"),
        output=entry.get("output"),
        cache_read=entry.get("cache_read"),
        cache_write=entry.get("cache_write"),
        cache_write_1h=entry.get("cache_write_1h"),
        threshold=int(entry.get("long_context_threshold") or 0),
        long=long,
        source="CCS override",
    )


@lru_cache(maxsize=1)
def overrides() -> dict:
    return json.loads(Path(__file__).with_name("overrides.json").read_text(encoding="utf-8"))


def lab_of(provider: str | None) -> str | None:
    """The lab behind a provider id: ``openai_token_sharing`` is still OpenAI."""
    if not provider:
        return None
    provider = provider.lower()
    if provider in GATEWAYS:
        return None
    for lab in LABS:
        if provider.startswith(lab):
            return lab
    return {"gemini": "google", "vertex_ai": "google", "claude": "anthropic"}.get(provider)


def names(model: str) -> list[str]:
    """Spellings to try: ``claude-opus-5-5`` is ``claude-opus-5.5`` in some lists."""
    raw = model.strip()
    lower = raw.lower()
    bare = _DATE_SUFFIX.sub("", lower.rsplit("/", 1)[-1])
    found = [raw, lower, bare, _DATE_SUFFIX.sub("", lower)]
    if match := re.match(r"^(claude-[a-z]+-\d+)-(\d+)$", bare):
        found.append(f"{match[1]}.{match[2]}")
    found.append(re.sub(r"(\d)\.(\d)", r"\1-\2", bare))
    aliases = overrides().get("aliases", {})
    found += [aliases[n] for n in list(found) if n in aliases]
    return list(dict.fromkeys(found))


def is_free(model: str) -> bool:
    """Free tiers say so in the id (``:free``, ``-free``)."""
    lower = model.lower()
    return lower.endswith((":free", "-free")) or "-free-" in lower


@dataclass
class PriceCatalog:
    models_dev: dict
    litellm: dict
    #: Date of the newest copy of each list, e.g. ``2026-12-23``.
    dates: dict[str, str] = field(default_factory=dict)
    #: Older catalogs, newest first, consulted for models the current lists dropped.
    older: Callable[[], Iterable[PriceCatalog]] | None = None

    def __post_init__(self) -> None:
        self._found: dict[tuple[str, str], list[Rate]] = {}
        # LiteLLM keys are "model" or "prefix/model"; index lab entries by bare name.
        self._ll_lab: dict[str, str] = {}
        for key in self.litellm:
            prefix, _, name = key.rpartition("/")
            if not prefix:
                self._ll_lab.setdefault(key.lower(), key)
            elif prefix.split("/")[0] in _LAB_PREFIXES:
                self._ll_lab.setdefault(name.lower(), key)

    @property
    def version(self) -> str:
        return max(self.dates.values(), default="none")

    @property
    def empty(self) -> bool:
        return not self.models_dev and not self.litellm

    def _md(self, provider: str, name: str) -> Rate | None:
        models = (self.models_dev.get(provider) or {}).get("models") or {}
        entry = models.get(name)
        return _from_models_dev(entry.get("cost"), f"models.dev {provider}") if entry else None

    def _ll(self, key: str | None) -> Rate | None:
        entry = self.litellm.get(key) if key else None
        return _from_litellm(entry, f"LiteLLM {key}") if entry else None

    def rates(self, model: str, provider: str | None) -> list[Rate]:
        """Candidate prices for a request, best first."""
        key = (model, (provider or "").lower())
        if key not in self._found:
            self._found[key] = self._search(model, provider)
        return self._found[key]

    def _search(self, model: str, provider: str | None) -> list[Rate]:
        result: list[Rate] = []
        spellings = names(model)
        manual = overrides().get("models", {})
        result += [_from_override(manual[n]) for n in spellings if n in manual]
        gateway = GATEWAYS.get((provider or "").lower())
        if gateway:
            for name in spellings:
                result += filter(None, (self._md(gateway[0], name),))
                if gateway[1]:
                    result += filter(None, (self._ll(f"{gateway[1]}/{name}"),))
        lab = lab_of(provider)
        labs = [lab] if lab else list(LABS)
        for name in spellings:
            result += filter(None, (self._ll(self._ll_lab.get(name)),))
            result += filter(None, (self._md(each, name) for each in labs))
        return result


def price_with(
    catalog: PriceCatalog, model: str | None, provider: str | None, usage: Usage, tiered: bool
) -> float | None:
    if not model:
        return None
    for rate in catalog.rates(model, provider):
        cost = rate.price(usage, tiered)
        if cost is not None:
            return cost
    if is_free(model):
        return 0.0
    # Retired models drop out of the lists; the last copy that had them still knows.
    for older in catalog.older() if catalog.older else ():
        for rate in older.rates(model, provider):
            cost = rate.price(usage, tiered)
            if cost is not None:
                return cost
    return None


# ---------------------------------------------------------------------------
# Dated copies on disk


class PriceStore:
    """``<root>/<list>/<YYYY-MM-DD>.json.zst``, one file per date the list changed."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._older: dict[str, PriceCatalog] = {}

    def _copies(self, name: str) -> list[Path]:
        folder = self.root / name
        return sorted(folder.glob("*.json.zst"), reverse=True) if folder.is_dir() else []

    @staticmethod
    def _read(path: Path) -> dict:
        with path.open("rb") as handle:
            data = zstandard.ZstdDecompressor().stream_reader(handle).read()
        return json.loads(data)

    def load(self) -> PriceCatalog:
        """The newest copy of each list (empty if never downloaded)."""
        data, dates = {}, {}
        for name in LISTS:
            copies = self._copies(name)
            data[name] = self._read(copies[0]) if copies else {}
            if copies:
                dates[name] = copies[0].name.split(".")[0]
        return PriceCatalog(data["models.dev"], data["litellm"], dates, older=self._older_catalogs)

    def _older_catalogs(self) -> Iterator[PriceCatalog]:
        """Earlier copies, newest first; each is read once and kept."""
        models_dev, litellm = self._copies("models.dev")[1:], self._copies("litellm")[1:]
        for index in range(max(len(models_dev), len(litellm))):
            key = f"{index}"
            if key not in self._older:
                md = self._read(models_dev[index]) if index < len(models_dev) else {}
                ll = self._read(litellm[index]) if index < len(litellm) else {}
                self._older[key] = PriceCatalog(md, ll)
            yield self._older[key]

    def age_hours(self) -> float | None:
        stamps = [c[0].stat().st_mtime for c in map(self._copies, LISTS) if c]
        if len(stamps) < len(LISTS):
            return None
        return (datetime.now(UTC).timestamp() - min(stamps)) / 3600

    def download(self, timeout: float = 60) -> bool:
        """Fetch both lists; returns True if either changed. Failures keep the last copy."""
        changed = False
        today = datetime.now(UTC).date().isoformat()
        for name, url in LISTS.items():
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "ccs-price-sync"})
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    body = response.read()
                json.loads(body)  # refuse to store a broken download
            except (OSError, ValueError) as exc:
                logger.warning("Could not download the %s price list: %s", name, exc)
                continue
            copies = self._copies(name)
            if copies and _digest(self._read(copies[0])) == _digest(json.loads(body)):
                copies[0].touch()  # unchanged; mark it as checked today
                continue
            target = self.root / name / f"{today}.json.zst"
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix(".tmp")
            temp.write_bytes(zstandard.ZstdCompressor(level=10).compress(body))
            temp.replace(target)
            self._older.clear()
            changed = True
        return changed


def _digest(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


class PriceSync:
    """Keeps the price lists at most a day old, in the background."""

    interval_hours = 24.0

    def __init__(self, store: PriceStore) -> None:
        self.store = store
        self._stop = threading.Event()
        #: Called after new prices are loaded, so costs can be recalculated.
        self.on_change: Callable[[], None] | None = None

    def start(self) -> None:
        threading.Thread(target=self._loop, name="ccs-prices", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def sync(self) -> bool:
        age = self.store.age_hours()
        if age is not None and age < self.interval_hours:
            return False
        if not self.store.download():
            return False
        set_catalog(self.store.load())
        if self.on_change:
            self.on_change()
        return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.sync()
            except Exception:  # noqa: BLE001 - keep the last prices and retry later
                logger.exception("Price sync failed")
            self._stop.wait(3600)


# ---------------------------------------------------------------------------
# The catalog in use

_lock = threading.Lock()
_current: PriceCatalog | None = None
_store: PriceStore | None = None


def configure(root: Path) -> PriceStore:
    """Use price lists stored under ``root`` (the app does this at startup)."""
    global _store, _current
    with _lock:
        _store = PriceStore(root)
        _current = None
        return _store


def catalog() -> PriceCatalog:
    global _current
    with _lock:
        if _current is None:
            _current = _store.load() if _store else PriceCatalog({}, {})
        return _current


def set_catalog(value: PriceCatalog) -> None:
    global _current
    with _lock:
        _current = value
