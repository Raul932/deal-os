"""Safe reading of the `data/imports/` files: names from the database or from an export are
checked before they become a path, and a bad file is skipped with a reason, never raised."""

import json
import re
from pathlib import Path

from app.services.cache import JsonValue

MAX_IMPORT_BYTES = 20_000_000
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]*$")


def safe_name(name: str) -> bool:
    """A single path component: letters, digits, `.`, `_` and `-`, no `..`, no separators."""
    return bool(_SAFE_NAME.fullmatch(name)) and ".." not in name


def path_under(base: Path, name: str, suffix: str) -> Path | None:
    """`base/<name><suffix>`, or `None` when `name` is not a safe single name or the resolved
    path leaves `base`."""
    if not safe_name(name):
        return None
    path = base / f"{name}{suffix}"
    try:
        if not path.resolve().is_relative_to(base.resolve()):
            return None
    except OSError:
        return None
    return path


def read_json(path: Path, warnings: list[str] | None = None) -> JsonValue | None:
    """The file's JSON, or `None` for a file that is too large, unreadable, not UTF-8 or not
    JSON. The reason is appended to `warnings`."""

    def skip(reason: str) -> None:
        if warnings is not None:
            warnings.append(f"{path.name}: {reason}")

    try:
        if path.stat().st_size > MAX_IMPORT_BYTES:
            skip(f"file over {MAX_IMPORT_BYTES // 1_000_000} MB, skipped")
            return None
        value: JsonValue = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        skip(f"unreadable ({type(error).__name__}), skipped")
    except UnicodeDecodeError:
        skip("not UTF-8, skipped")
    except ValueError:
        skip("not valid JSON (truncated?), skipped")
    else:
        return value
    return None
