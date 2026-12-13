"""Every creator is priced from a base fee: no views × CPM price is ever shown."""

from app.config import load_pricing
from app.services.creator_pricing import NO_BRAND, price_creator, pricing_view
from app.services.creators import CreatorTerms
from app.services.pricing import starting_fee


def test_starting_fee_is_the_old_price_in_whole_euros() -> None:
    assert starting_fee(123_456, 10.0) == 1235.0  # 1234.56 rounds half-up to whole euros
    assert starting_fee(100_500, 5.0) == 503.0  # 502.5 → 503


def test_a_creator_without_a_fee_is_priced_from_a_starting_base_fee() -> None:
    cfg = load_pricing()
    price = price_creator(123_456, 10.0, CreatorTerms(None, (), {}), NO_BRAND, cfg)
    assert price.build.mode == "premium"
    assert price.build.base_cpm_eur is None
    assert price.build.base_eur == 1235.0


def test_a_set_base_fee_wins() -> None:
    cfg = load_pricing()
    price = price_creator(123_456, 10.0, CreatorTerms(4000.0, (), {}), NO_BRAND, cfg)
    assert price.build.base_eur == 4000.0


def test_the_editor_shows_a_base_fee_for_everyone() -> None:
    view = pricing_view(123_456, 10.0, CreatorTerms(None, (), {}), [], load_pricing())
    assert view.mode == "premium"
    assert view.base_eur == 1235.0
    assert view.cpm_eur is None
