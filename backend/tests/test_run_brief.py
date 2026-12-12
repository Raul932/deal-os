import json
import sqlite3

from app.config import MOCKS_DIR
from app.models.schemas import Offer
from scripts.run_brief import recompute


def mock_offer() -> Offer:
    """The contract fixture, used only as test input for the recompute check."""
    return Offer.model_validate(json.loads((MOCKS_DIR / "offer.json").read_text(encoding="utf-8")))


def test_recompute_checks_tier2_total() -> None:
    offer = mock_offer()
    assert recompute(offer) == "OK"
    offer.tier2.total_eur = round(offer.tier2.total_eur + 0.01, 2)
    assert recompute(offer).startswith("MISMATCH tier2 total")


def test_recompute_flags_tier2_over_cap() -> None:
    offer = mock_offer()
    offer.tier2.internal_assets[0].price_eur += 30000  # €66,900 → €96,900, cap €88,000
    offer.tier2.total_eur += 30000
    assert recompute(offer).startswith("OVER CAP tier2")


def test_offers_link_media_on_the_dev_server(conn: sqlite3.Connection) -> None:
    """Offers store media URLs under the request's base URL: TestClient's default
    `http://testserver` would leave evidence frames that no browser can load. The `conn`
    fixture points the app's lifespan at a temporary database, never the real `data/`."""
    from scripts.run_brief import app_client

    with app_client() as client:
        assert str(client.base_url) == "http://localhost:8000"
