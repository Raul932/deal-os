"""OAuth tokens live only in `data/secrets/youtube_tokens.json` (gitignored with `data/`),
never in the database, the cache or a log. The database keeps an opaque reference."""

import json
import threading
import uuid
from collections.abc import Iterable
from pathlib import Path

from app.config import data_dir
from app.services.cache import JsonValue, _write_atomic, as_dict, as_str  # pyright: ignore[reportPrivateUsage]
from app.services.google_oauth import TokenSet

# Every load-modify-write holds this lock: request handlers run in a thread pool.
_LOCK = threading.Lock()


def tokens_path() -> Path:
    return data_dir() / "secrets" / "youtube_tokens.json"


def _load() -> dict[str, JsonValue]:
    path = tokens_path()
    if not path.is_file():
        return {}
    return as_dict(json.loads(path.read_text(encoding="utf-8")))


def _entry(tokens: TokenSet, channel_id: str) -> dict[str, JsonValue]:
    return {
        "access_token": tokens.access_token,
        "refresh_token": tokens.refresh_token,
        "expires_at": tokens.expires_at,
        "scope": tokens.scope,
        "channel_id": channel_id,
    }


def save_tokens(tokens: TokenSet, channel_id: str) -> str:
    """Stores the tokens and returns the reference to keep in the database."""
    ref = uuid.uuid4().hex
    with _LOCK:
        stored = _load()
        stored[ref] = _entry(tokens, channel_id)
        _write_atomic(tokens_path(), stored)
    return ref


def load_tokens(ref: str) -> TokenSet | None:
    """The tokens behind a reference, or None if they are gone."""
    with _LOCK:
        entry = _load().get(ref)
    if entry is None:
        return None
    fields = as_dict(entry)
    access = as_str(fields.get("access_token"))
    expires = fields.get("expires_at")
    if access is None or isinstance(expires, bool) or not isinstance(expires, (int, float)):
        return None
    return TokenSet(
        access_token=access,
        refresh_token=as_str(fields.get("refresh_token")),
        expires_at=float(expires),
        scope=as_str(fields.get("scope")) or "",
    )


def update_tokens(ref: str, tokens: TokenSet) -> None:
    """Replaces the tokens behind a reference (after a refresh)."""
    with _LOCK:
        stored = _load()
        previous = as_dict(stored.get(ref))
        stored[ref] = _entry(tokens, as_str(previous.get("channel_id")) or "")
        _write_atomic(tokens_path(), stored)


def delete_tokens(refs: Iterable[str]) -> None:
    with _LOCK:
        stored = _load()
        drop = [ref for ref in refs if ref in stored]
        if not drop:
            return
        for ref in drop:
            del stored[ref]
        _write_atomic(tokens_path(), stored)
