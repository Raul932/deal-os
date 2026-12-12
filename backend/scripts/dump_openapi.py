"""Write the app's OpenAPI schema to a file without starting a server.

Run from backend/:  uv run python -m scripts.dump_openapi ../contracts/openapi.json
"""

import json
import sys
from pathlib import Path

from app.main import app


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m scripts.dump_openapi <output.json>")
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    schema = json.dumps(app.openapi(), indent=2, sort_keys=True)
    out.write_text(schema + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
