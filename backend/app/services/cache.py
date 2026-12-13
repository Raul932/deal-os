"""Disk cache for every external call: `<cache root>/<namespace>/<sha256>.json`, keyed by a hash
of the namespace and the request. The cache root is the main checkout's `data/cache/` whatever
`DATA_DIR` is (`CACHE_DIR` overrides it), so every data folder, worktree and scratch copy reuses
an answer (LLM, picture, YouTube, Apify, ...) instead of paying for it again (#219). Secrets
are never part of the request: callers add them at send time only. With `DEMO_MODE=1` a miss
raises instead of going over the network."""

import hashlib
import json
import os
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from app.config import data_dir, shared_root

JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]


# Readers for untrusted API JSON: a wrong type gives an empty value, never a crash.


def as_dict(value: JsonValue) -> dict[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def as_list(value: JsonValue) -> list[JsonValue]:
    return value if isinstance(value, list) else []


def as_str(value: JsonValue) -> str | None:
    return value if isinstance(value, str) and value else None


def as_int(value: JsonValue) -> int | None:
    """Ints, and the digit strings the Data API uses for counts."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None


class CacheMissError(RuntimeError):
    """DEMO_MODE is on and the request is not in the cache."""


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0


stats = CacheStats()


def reset_stats() -> None:
    stats.hits = 0
    stats.misses = 0


def request_key(namespace: str, request: Mapping[str, JsonValue]) -> str:
    canonical = json.dumps(
        {"namespace": namespace, "request": dict(request)},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def cache_root() -> Path:
    """Where every cached answer lives: `CACHE_DIR`, else the main checkout's `data/cache/`.
    Read on every call so tests can redirect it."""
    configured = os.environ.get("CACHE_DIR")
    return Path(configured) if configured else shared_root() / "data" / "cache"


def _path(namespace: str, request: Mapping[str, JsonValue]) -> Path:
    return cache_root() / namespace / f"{request_key(namespace, request)}.json"


def _local_path(namespace: str, request: Mapping[str, JsonValue]) -> Path:
    """Where the answer was kept before #219: the data folder's own `cache/`."""
    return data_dir() / "cache" / namespace / f"{request_key(namespace, request)}.json"


def is_cached(namespace: str, request: Mapping[str, JsonValue]) -> bool:
    """Whether `cached` would serve this request without a call: from the shared cache or from
    this data folder's own old `cache/`."""
    return _path(namespace, request).is_file() or _local_path(namespace, request).is_file()


def demo_mode() -> bool:
    return os.environ.get("DEMO_MODE", "").strip().lower() in {"1", "true", "yes"}


def _write_atomic(path: Path, value: JsonValue) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def cached(
    namespace: str,
    request: Mapping[str, JsonValue],
    fetch: Callable[[], JsonValue],
    *,
    refresh: bool = False,
) -> JsonValue:
    """Returns the cached response for `request`, or calls `fetch` and stores its result. An
    answer found only in this data folder's own `cache/` is copied to the shared one, not
    fetched again."""
    path = _path(namespace, request)
    if not refresh and path.is_file():
        stats.hits += 1
        return cast(JsonValue, json.loads(path.read_text(encoding="utf-8")))
    local = _local_path(namespace, request)
    if not refresh and local != path and local.is_file():
        stats.hits += 1
        value = cast(JsonValue, json.loads(local.read_text(encoding="utf-8")))
        _write_atomic(path, value)
        return value
    if demo_mode():
        raise CacheMissError(f"{namespace}: not cached and DEMO_MODE is on")
    stats.misses += 1
    value = fetch()
    _write_atomic(path, value)
    return value
