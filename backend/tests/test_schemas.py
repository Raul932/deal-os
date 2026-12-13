import pytest
from pydantic import BaseModel, ValidationError

from app.models.schemas import (
    AnalyzeUrlEvent,
    AudienceEstimate,
    AudioMention,
    BrandContact,
    Campaign,
    CampaignSummary,
    CompetitorExpansion,
    ContactStatusUpdate,
    Exposure,
    InVoiceConcept,
    Opportunity,
    ParsedBrief,
    PitchEmail,
    RunEvent,
    Scene,
    SceneOpportunity,
    SceneRewrite,
    SponsorCreate,
    SponsorUpdate,
    VisualDetection,
)

LLM_KEY_FIELDS: dict[type[BaseModel], set[str]] = {  # the implementation plan's Schemas table
    ParsedBrief: {
        "brand",
        "category",
        "budget_eur",
        "target_age_bands",
        "target_countries",
        "objectives",
        "mandatory_messages",
        "exclusions",
        "timeline",
        "max_under18_share",
        "creators_wanted",  # #131: the brief parse asks for it; DEMO_MODE replays the old key
        "objective_stage",  # #131 Part G: the funnel stage; older cached requests lack it
        "target_default",  # #159: set by code on a Radar build, never asked of the model
    },
    CompetitorExpansion: {
        "category",
        "competitors",
        "adjacent_categories",
        "cooldown_days",
        "name_variants",
    },
    AudioMention: {"brand", "is_sponsored", "quote", "timestamp_sec", "confidence"},
    VisualDetection: {"brand", "tile_index", "kind", "description", "confidence"},
    AudienceEstimate: {
        "age_band_shares",
        "confidence",
        "country_shares",
        "language_mix",
        "sentiment",
    },
    Scene: {"scene_number", "heading", "text"},
    SceneOpportunity: {
        "scene_number",
        "source_lines",
        "category",
        "integration_level",
        "character",
        "fit_score",
        "fit_reason",
        "safety_flag",
        "safety_reason",
    },
    SceneRewrite: {"original_lines", "subtle_lines", "hero_lines"},
    InVoiceConcept: {"title", "hook", "format", "beats", "quoted_snippet_id"},
    CampaignSummary: {"angle", "key_messages"},
    # The model writes PitchDraft; `contact` is added by code (#37).
    PitchEmail: {"subject", "body", "evidence_bullets", "contact"},
}


@pytest.mark.parametrize(("model", "fields"), LLM_KEY_FIELDS.items())
def test_llm_schema_fields_match_the_plan(model: type[BaseModel], fields: set[str]) -> None:
    assert set(model.model_fields) == fields


def test_run_event_fields() -> None:
    assert set(RunEvent.model_fields) == {"step", "status", "detail", "result_id"}
    assert set(AnalyzeUrlEvent.model_fields) == {
        "step",
        "status",
        "detail",
        "result_id",
        "result",
    }
    assert issubclass(AnalyzeUrlEvent, RunEvent)


@pytest.mark.parametrize("score", [0, 11])
def test_fit_score_is_one_to_ten(score: int) -> None:
    with pytest.raises(ValidationError):
        SceneOpportunity(
            scene_number=1,
            source_lines=[],
            category="coffee",
            integration_level="prop",
            character=None,
            fit_score=score,
            fit_reason="",
            safety_flag=False,
            safety_reason=None,
        )


def test_sponsor_update_can_be_empty() -> None:
    assert SponsorUpdate().model_dump(exclude_none=True) == {}


def test_sponsor_create_defaults() -> None:
    s = SponsorCreate(brand="X", category="coffee")
    assert (s.cooldown_days, s.budget_tier, s.is_ecosystem_partner, s.competitors) == (
        60,
        "mid",
        False,
        [],
    )


def test_parsed_brief_allows_unstated_fields() -> None:
    brief = ParsedBrief.model_validate(
        {
            "brand": None,
            "category": None,
            "budget_eur": None,
            "target_age_bands": [],
            "target_countries": [],
            "objectives": [],
            "mandatory_messages": [],
            "exclusions": [],
        }
    )
    assert brief.budget_eur is None


def _brief(**extra: object) -> dict[str, object]:
    return {
        "brand": "Ursus",
        "category": "beer",
        "budget_eur": 70000,
        "target_age_bands": ["18-24", "25-34"],
        "target_countries": ["RO"],
        "objectives": [],
        "mandatory_messages": [],
        "exclusions": [],
        **extra,
    }


def test_parsed_brief_under18_share_bounds() -> None:
    assert ParsedBrief.model_validate(_brief()).max_under18_share is None
    assert ParsedBrief.model_validate(_brief(max_under18_share=0.1)).max_under18_share == 0.1
    for bad in (1.5, -0.1):
        with pytest.raises(ValidationError):
            ParsedBrief.model_validate(_brief(max_under18_share=bad))


def test_parsed_brief_rejects_unknown_age_band() -> None:
    with pytest.raises(ValidationError):
        ParsedBrief.model_validate(
            {
                "brand": "Pepsi",
                "category": "soft_drinks",
                "budget_eur": 40000,
                "target_age_bands": ["16-24"],
                "target_countries": [],
                "objectives": [],
                "mandatory_messages": [],
                "exclusions": [],
            }
        )


def test_campaign_spend_is_marked_estimate_and_opportunity_has_partner_flag() -> None:
    assert Campaign.model_fields["est_spend_is_estimate"].default is True
    assert Opportunity.model_fields["campaign_brand_is_partner"].is_required()


_OPPORTUNITY = {
    "id": 1,
    "campaign_id": 1,
    "campaign_brand": "Lidl",
    "campaign_brand_is_partner": False,
    "brand": "Kaufland",
    "category": "grocery_retail",
    "is_active": False,
    "budget_tier": "mid",
    "score": 0.5,
    "why_now": "x",
    "est_budget_eur": 1000.0,
}

_CONTACT = {
    "id": 1,
    "brand": "Lidl",
    "handles": ["lidlromania"],
    "value": "presa@lidl.ro",
    "channel": "email",
    "kind": "generic",
    "source_url": "https://corporate.lidl.ro/presa",
    "found_at": "2026-12-12",
    "status": "unverified",
}


def test_opportunity_defaults_to_competitor_without_contact() -> None:
    o = Opportunity.model_validate(_OPPORTUNITY)
    assert o.kind == "competitor"
    assert o.contact is None


def test_opportunity_carries_kind_and_contact() -> None:
    o = Opportunity.model_validate({**_OPPORTUNITY, "kind": "same_brand", "contact": _CONTACT})
    assert o.kind == "same_brand"
    assert o.contact == BrandContact.model_validate(_CONTACT)


def test_brand_contact_rejects_unknown_status() -> None:
    with pytest.raises(ValidationError):
        BrandContact.model_validate({**_CONTACT, "status": "maybe"})


def test_contact_status_update_rejects_unknown_status() -> None:
    assert ContactStatusUpdate(status="opted_out").status == "opted_out"
    with pytest.raises(ValidationError):
        ContactStatusUpdate.model_validate({"status": "maybe"})


def test_exposure_is_story_is_optional() -> None:
    assert Exposure.model_fields["is_story"].default is None
