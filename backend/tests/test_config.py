import json
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from pydantic import ValidationError

from app.config import (
    PRICING_PATH,
    data_dir,
    db_path,
    load_categories,
    load_category_audience,
    load_pricing,
)
from app.services.severity import EXCLUSION_CATEGORIES


def test_pricing_yaml_has_the_twenty_four_keys() -> None:
    raw = cast(dict[str, Any], yaml.safe_load(PRICING_PATH.read_text(encoding="utf-8")))
    assert set(raw) == {
        "creator_cpm_eur",
        "slot_base_eur",
        "integration_multiplier",
        "cast_reach_factor",
        "tier2_budget_multiplier",
        "campaign_gap_days",
        "campaign_min_creators",
        "creator_tier_min_views",
        "campaign_window_days",
        "opportunity_active_days",
        "opportunity_decay_days",
        "budget_tier_weight",
        "counter_budget_steps",
        "watchlist_auto_promote",
        "watchlist_trending_results",
        "watchlist_non_creator_names",
        "watchlist_non_creator_words",
        "brand_factor",
        "instagram_reach_rate",
        "future_stars",
        "selection",
        "deliverables",
        "deal_terms",
        "opportunity_score",
        "radar_spend_floor_eur",
        "catalog_suggestions",
    }


def test_load_pricing_values() -> None:
    p = load_pricing()
    assert p.creator_cpm_eur.default == 10
    assert p.creator_cpm_eur.by_tier == {"micro": 8, "mid": 10, "top": 14}
    assert p.slot_base_eur == {"film": 6000, "youtube_show": 2500, "music_video": 3000}
    assert p.integration_multiplier == {"subtle": 1.0, "prop": 2.0, "hero": 4.0}
    assert (p.cast_reach_factor.per_million_median_views, p.cast_reach_factor.max) == (0.25, 2.0)
    assert (p.tier2_budget_multiplier, p.campaign_gap_days, p.campaign_min_creators) == (
        2.2,
        21,
        1,
    )
    assert p.creator_tier_min_views == {"mid": 50000, "top": 500000}
    assert (p.campaign_window_days, p.opportunity_active_days, p.opportunity_decay_days) == (
        90,
        30,
        14,
    )
    assert p.budget_tier_weight == {"low": 0.5, "mid": 0.75, "high": 1.0}
    assert (p.watchlist_auto_promote, p.watchlist_trending_results) == (15, 50)


def test_data_dir_follows_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    assert data_dir() == tmp_path / "d"
    assert data_dir().is_dir()
    assert db_path() == tmp_path / "d" / "deal_os.db"


def test_shared_root_ignores_git_dir_without_checkout(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    from app import config

    class Done:
        stdout = "/nowhere/bare.git\n"

    def fake_run(*_args: object, **_kwargs: object) -> Done:
        return Done()

    monkeypatch.setattr(subprocess, "run", fake_run)
    config.shared_root.cache_clear()
    try:
        assert config.shared_root() == config.REPO_ROOT
    finally:
        config.shared_root.cache_clear()


def _pricing_with(**brand_factor: Any) -> dict[str, Any]:
    raw = cast(dict[str, Any], yaml.safe_load(PRICING_PATH.read_text(encoding="utf-8")))
    raw["brand_factor"] = {**raw["brand_factor"], **brand_factor}
    return raw


@pytest.mark.parametrize("bad", [0, -1.0, 10.5, float("inf"), float("nan")])
def test_brand_factor_values_must_be_finite_and_bounded(bad: float, tmp_path: Path) -> None:
    for patch in ({"default": bad}, {"ecosystem_partner": bad}, {"by_category": {"beer": bad}}):
        path = tmp_path / "pricing.yaml"
        path.write_text(json.dumps(_pricing_with(**patch)), encoding="utf-8")
        with pytest.raises(ValueError):
            load_pricing(path)


def test_brand_factor_category_must_exist_in_categories_yaml(tmp_path: Path) -> None:
    path = tmp_path / "pricing.yaml"
    path.write_text(json.dumps(_pricing_with(by_category={"energy-drinks": 1.15})), "utf-8")
    with pytest.raises(ValueError, match="energy-drinks"):
        load_pricing(path)


def test_future_stars_config() -> None:
    fs = load_pricing().future_stars
    assert fs.min_posts == 10
    assert fs.window_posts * 2 <= fs.min_posts
    assert fs.weights.growth + fs.weights.cadence + fs.weights.engagement == pytest.approx(1.0)
    assert set(fs.restricted_categories) <= set(EXCLUSION_CATEGORIES)


def test_selection_config() -> None:
    s = load_pricing().selection
    assert (s.max_creators, s.good_fit_min, s.fallback_creators, s.high_cpm_ratio) == (
        6,
        0.6,
        3,
        3.0,
    )


def test_future_stars_discovery_config() -> None:
    fs = load_pricing().future_stars
    assert fs.discovery.youtube_max_searches * 100 <= 1000  # at most a tenth of the daily quota
    assert fs.seeds.tiktok_hashtags and fs.seeds.tiktok_queries and fs.seeds.youtube_queries
    assert not any(tag.startswith("#") for tag in fs.seeds.tiktok_hashtags)


def test_deliverable_format_keys_must_be_known_formats(tmp_path: Path) -> None:
    raw = cast(dict[str, Any], yaml.safe_load(PRICING_PATH.read_text(encoding="utf-8")))
    load_pricing()  # the shipped config passes
    raw["deliverables"]["formats"]["instagram_live"] = {"platform": "instagram", "share": 0.75}
    path = tmp_path / "pricing.yaml"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="instagram_live"):
        load_pricing(path)


def _pricing_with_terms(tmp_path: Path, **deal_terms: Any) -> Path:
    raw = cast(dict[str, Any], yaml.safe_load(PRICING_PATH.read_text(encoding="utf-8")))
    raw["deal_terms"] = {**raw["deal_terms"], **deal_terms}
    path = tmp_path / "pricing.yaml"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def test_deal_terms_exclusivity_needs_exactly_the_two_lengths(tmp_path: Path) -> None:
    load_pricing()  # the shipped config passes
    missing = _pricing_with_terms(tmp_path, exclusivity={"3_months": 1.3})
    with pytest.raises(ValueError, match="exactly 3_months, 6_months"):
        load_pricing(missing)
    misspelled = _pricing_with_terms(tmp_path, exclusivity={"3_months": 1.3, "6_month": 1.5})
    with pytest.raises(ValueError, match="6_month"):
        load_pricing(misspelled)


@pytest.mark.parametrize("bad", [0.9, 0, -1.0, 10.5, float("inf")])
def test_deal_term_factors_are_surcharges(bad: float, tmp_path: Path) -> None:
    for patch in (
        {"exclusivity": {"3_months": bad, "6_months": 1.5}},
        {"usage_rights": bad},
        {"peak_season": bad},
    ):
        with pytest.raises(ValueError):
            load_pricing(_pricing_with_terms(tmp_path, **patch))


# --- Category default audience (#159) ----------------------------------------------------

ONE = {"age_bands": ["18-24"], "countries": ["RO"]}


def test_category_audience_covers_every_category() -> None:
    defaults = load_category_audience()
    assert set(defaults.by_category) == set(load_categories())
    for target in (defaults.default, *defaults.by_category.values()):
        assert target.age_bands
        assert target.countries
        assert all(len(c) == 2 and c.isupper() for c in target.countries)


def test_category_audience_rejects_an_unknown_category(tmp_path: Path) -> None:
    raw = {c: ONE for c in load_categories()}
    raw["space_travel"] = ONE
    path = tmp_path / "category_audience.yaml"
    path.write_text(
        json.dumps({"default": ONE, "by_category": raw}), encoding="utf-8"
    )  # JSON is YAML
    with pytest.raises(ValidationError):
        load_category_audience(path)


def test_category_audience_rejects_a_missing_category(tmp_path: Path) -> None:
    raw = {c: ONE for c in load_categories()[1:]}
    path = tmp_path / "category_audience.yaml"
    path.write_text(
        json.dumps({"default": ONE, "by_category": raw}), encoding="utf-8"
    )  # JSON is YAML
    with pytest.raises(ValidationError):
        load_category_audience(path)


def test_category_audience_rejects_a_bad_band(tmp_path: Path) -> None:
    raw = {c: ONE for c in load_categories()}
    raw["beauty"] = {"age_bands": ["20-30"], "countries": ["RO"]}
    path = tmp_path / "category_audience.yaml"
    path.write_text(
        json.dumps({"default": ONE, "by_category": raw}), encoding="utf-8"
    )  # JSON is YAML
    with pytest.raises(ValidationError):
        load_category_audience(path)


def test_category_target_falls_back_to_the_general_default() -> None:
    defaults = load_category_audience()
    assert defaults.target("beauty") == (defaults.by_category["beauty"], "beauty")
    assert defaults.target("uncategorized") == (defaults.default, "general")
    assert defaults.target(None) == (defaults.default, "general")


def test_catalog_suggestions_config(tmp_path: Path) -> None:  # #162
    cfg = load_pricing().catalog_suggestions
    assert (cfg.max_model_calls_per_scan, cfg.retry_failed_hours) == (5, 24)
    raw = cast(dict[str, Any], yaml.safe_load(PRICING_PATH.read_text(encoding="utf-8")))
    for bad in ({"max_model_calls_per_scan": 0}, {"retry_failed_hours": 0}, {"extra": 1}):
        raw["catalog_suggestions"] = {**raw["catalog_suggestions"], **bad}
        path = tmp_path / "pricing.yaml"
        path.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(ValueError):
            load_pricing(path)
