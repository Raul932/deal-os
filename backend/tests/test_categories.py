import csv

from app.config import SEED_DIR, load_categories


def test_shared_list_is_the_seed_categories() -> None:
    with (SEED_DIR / "brands.csv").open(encoding="utf-8") as f:
        seeded = {row["category"] for row in csv.DictReader(f)}
    assert set(load_categories()) == seeded
    assert len(load_categories()) == 25
