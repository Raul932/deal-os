import json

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
