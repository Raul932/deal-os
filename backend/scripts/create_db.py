"""Create the SQLite database with all tables. Safe to run again.

Run from backend/:  uv run python -m scripts.create_db
"""

from app.config import db_path
from app.models.db import TABLES, connect, create_tables


def main() -> None:
    conn = connect()
    try:
        create_tables(conn)
    finally:
        conn.close()
    print(f"Database: {db_path()}")
    print(f"Tables ({len(TABLES)}): {', '.join(TABLES)}")


if __name__ == "__main__":
    main()
