"""OAuth tokens live only in `data/secrets/youtube_tokens.json` (gitignored with `data/`),
never in the database, the cache or a log. The database keeps an opaque reference."""

import json
import uuid
from collections.abc import Iterable
from pathlib import Path

from app.config import data_dir
from app.services.cache import JsonValue, _write_atomic, as_dict  # pyright: ignore[reportPrivateUsage]
from app.services.google_oauth import TokenSet


def tokens_path() -> Path:
    return data_dir() / "secrets" / "youtube_tokens.json"


def _load() -> dict[str, JsonValue]:
    path = tokens_path()
    if not path.is_file():
        return {}
    return as_dict(json.loads(path.read_text(encoding="utf-8")))


def save_tokens(tokens: TokenSet, channel_id: str) -> str:
    """Stores the tokens and returns the reference to keep in the database."""
    ref = uuid.uuid4().hex
    stored = _load()
    stored[ref] = {
        "access_token": tokens.access_token,
        "refresh_token": tokens.refresh_token,
        "expires_at": tokens.expires_at,
        "scope": tokens.scope,
        "channel_id": channel_id,
    }
    _write_atomic(tokens_path(), stored)
    return ref


def delete_tokens(refs: Iterable[str]) -> None:
    stored = _load()
    drop = [ref for ref in refs if ref in stored]
    if not drop:
        return
    for ref in drop:
        del stored[ref]
    _write_atomic(tokens_path(), stored)
