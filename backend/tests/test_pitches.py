"""Pitch facts, placeholder drafts and evidence bullets (#35, AC-10)."""

import json
import re
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.models.schemas import (
    BrandContact,
    Campaign,
    CampaignCreator,
    CreatorEdit,
    Exposure,
    Offer,
    Opportunity,
    PitchEmail,
)
from app.services.llm import LlmValidationError
from app.services.pitches import (
    PitchDraft,
    campaign_evidence_bullets,
    campaign_source,
    check_draft,
    fill,
    fmt_date,
    fmt_eur,
    fmt_int,
    generate_pitch,
    offer_source,
    person_notice,
    same_brand_source,
    with_notice,
)
from tests.test_llm import FakeClient
from tests.test_offers import sample_offer


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LLM answers are cached in a temp directory, never in `data/cache/`."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)*", text))


def exposure(exposure_id: int, name: str, url: str, day: int) -> Exposure:
    return Exposure(
        id=exposure_id,
        creator_id=exposure_id,
        creator_name=name,
        brand="Wolt",
        category="food_delivery",
        exposure_type="paid_ad",
        platform="tiktok",
        post_url=url,
        posted_at=datetime(2026, 12, day, 18, 0, tzinfo=UTC),
        evidence_url=url + "?t=12",
    )


def sample_campaign() -> Campaign:
    return Campaign(
        id=4,
        brand="Wolt",
        category="food_delivery",
        creators=[
            CampaignCreator(creator_id=1, name="Ana", is_roster=False, views=400_000),
            CampaignCreator(creator_id=2, name="Bogdan", is_roster=True, views=300_000),
        ],
        first_seen=date(2026, 12, 1),
        last_seen=date(2026, 12, 7),
        total_views=700_000,
        est_spend_eur=12_400.0,
        angle_summary="Mâncare livrată noaptea",
        key_messages=["#adorpeWolt", "Livrare rapidă"],
        evidence=[
            exposure(1, "Ana", "https://www.tiktok.com/@ana/video/111", 1),
            exposure(2, "Bogdan", "https://www.tiktok.com/@bogdan/video/222", 7),
        ],
    )


def sample_opportunity() -> Opportunity:
    return Opportunity(
        id=9,
        campaign_id=4,
        campaign_brand="Wolt",
        campaign_brand_is_partner=True,
        brand="Glovo",
        category="food_delivery",
        is_active=True,
        budget_tier="high",
        score=0.8,
        why_now="Wolt is running a campaign",
        est_budget_eur=25_000.0,
    )


def draft(subject: str, body: str) -> str:
    return json.dumps({"subject": subject, "body": body})


def test_formatters() -> None:
    assert fmt_int(400000) == "400.000"
    assert fmt_int(950) == "950"
    assert fmt_eur(12400.0) == "12.400 €"
    assert fmt_eur(2499.6) == "2.500 €"
    assert fmt_date(date(2026, 12, 1)) == "01.12.2026"


KEYS = {"brand", "tier1_total_eur"}


def check(subject: str, body: str) -> None:
    check_draft(PitchDraft(subject=subject, body=body), KEYS)


@pytest.mark.parametrize(
    "text",
    [
        "Pret 400 euro",
        "Top 3 creatori",
        "Pret {pret}",
        "Propunere pentru {Brand}",
        "Pentru {{brand}}",
        "Pentru { brand }",
        "Pentru {tier-1}",
        "Avem trei creatori",
        "Peste două sute de mii",
        "Over THREE million views",
        "Un milion de vizualizari",
        "ten creators",
    ],
)
def test_check_rejects_bad_drafts(text: str) -> None:
    with pytest.raises(ValueError):
        check("Oferta", text)
    with pytest.raises(ValueError):
        check(text, "x")


def test_check_allows_plain_words_and_known_keys() -> None:
    check("Operatiune noua {brand}", "Un creator, pret {tier1_total_eur}")


def test_fill_unknown_placeholder() -> None:
    with pytest.raises(LlmValidationError, match=r"\{pret\}"):
        fill("{pret}", {})
    assert fill("{a} si {a} {b}", {"a": "1", "b": "x"}) == "1 si 1 x"


def test_offer_facts() -> None:
    offer = sample_offer()
    facts = offer_source(offer, "Test Org", None).facts
    assert facts == {
        "sender": "Test Org",
        "brand": "Pepsi",
        "category": "soft_drinks",
        "creators": "Alpha",
        "creator_count": "1",
        "combined_median_views": "100.000",
        "tier1_total_eur": "2.500 €",
        "tier2_total_eur": "0 €",
        "cooldown_days": "60",
    }


def test_offer_pitch_numbers_all_come_from_facts() -> None:
    offer = sample_offer()
    src = offer_source(offer, "Test Org", None)
    fake = FakeClient(
        [
            draft(
                "Propunere pentru {brand}",
                "Va propunem {creator_count} creator ({creators}), cu {combined_median_views} "
                "vizualizari mediane, la {tier1_total_eur}. Exclusivitate {cooldown_days} zile.",
            )
        ]
    )
    pitch = generate_pitch(src, fake)
    assert pitch.subject == "Propunere pentru Pepsi"
    assert numbers(pitch.subject + pitch.body) <= numbers(" ".join(src.facts.values()))
    assert numbers(pitch.body)
    assert fmt_eur(offer.tier1.total_eur) in pitch.body


def test_campaign_facts_and_numbers() -> None:
    campaign, opportunity = sample_campaign(), sample_opportunity()
    src = campaign_source(campaign, "Glovo", opportunity, "Org")
    assert src.facts["competitor_brand"] == "Wolt"
    assert src.facts["brand"] == "Glovo"
    assert src.facts["total_views"] == "700.000"
    assert src.facts["estimated_competitor_spend_eur"] == "12.400 €"
    assert src.facts["first_seen"] == "01.12.2026"
    assert src.facts["last_seen"] == "07.12.2026"
    assert src.facts["creators"] == "Ana, Bogdan"
    assert src.facts["creator_count"] == "2"
    assert src.facts["key_messages"] == "#adorpeWolt; Livrare rapidă"
    assert src.facts["budget_eur"] == fmt_eur(opportunity.est_budget_eur or 0.0)
    assert "budget_eur" not in campaign_source(campaign, "Glovo", None, "Org").facts
    fake = FakeClient(
        [
            draft(
                "{competitor_brand} a cumparat creatori",
                "Intre {first_seen} si {last_seen}, {competitor_brand} a strans {total_views} "
                "vizualizari (~{estimated_competitor_spend_eur}). Propunem {budget_eur}.",
            )
        ]
    )
    pitch = generate_pitch(src, fake)
    assert numbers(pitch.subject + pitch.body) <= numbers(" ".join(src.facts.values()))
    assert "700.000" in pitch.body


def test_evidence_bullets_keep_links_unchanged() -> None:
    campaign = sample_campaign()
    src = campaign_source(campaign, "Glovo", None, "Org")
    assert src.evidence_bullets == [
        "Ana · 01.12.2026 · https://www.tiktok.com/@ana/video/111?t=12",
        "Bogdan · 07.12.2026 · https://www.tiktok.com/@bogdan/video/222?t=12",
    ]
    for e in campaign.evidence:
        assert sum(e.evidence_url in b for b in src.evidence_bullets) == 1
    pitch = generate_pitch(src, FakeClient([draft("Subiect", "Corp")]))
    assert pitch.evidence_bullets == src.evidence_bullets


def test_offer_from_campaign_uses_its_evidence() -> None:
    offer: Offer = sample_offer().model_copy(update={"source_campaign_id": 4})
    src = offer_source(offer, "Org", sample_campaign())
    assert (
        src.evidence_bullets == campaign_source(sample_campaign(), "x", None, "y").evidence_bullets
    )


def test_offer_without_campaign_lists_creators() -> None:
    src = offer_source(sample_offer(), "Org", None)
    assert src.evidence_bullets == ["Alpha · 100.000 vizualizări mediane"]


def test_digit_answer_retries_then_fails() -> None:
    bad = draft("Oferta", "Pret 2500 euro")
    fake = FakeClient([bad, bad])
    with pytest.raises(LlmValidationError):
        generate_pitch(offer_source(sample_offer(), "Org", None), fake)
    assert len(fake.calls) == 2


def test_unknown_placeholder_answer_fails() -> None:
    bad = draft("Oferta", "Pret {pret}")
    fake = FakeClient([bad, bad])
    with pytest.raises(LlmValidationError, match="failed validation twice"):
        generate_pitch(offer_source(sample_offer(), "Org", None), fake)
    assert len(fake.calls) == 2


def test_unknown_placeholder_is_retried_and_never_cached() -> None:
    src = offer_source(sample_offer(), "Org", None)
    bad, good = draft("Oferta", "Pret {pret}"), draft("Oferta {brand}", "Pret {tier1_total_eur}")
    fake = FakeClient([bad, good])
    pitch = generate_pitch(src, fake)
    assert pitch.subject == "Oferta Pepsi" and "2.500 €" in pitch.body
    assert len(fake.calls) == 2
    assert "unknown placeholder" in fake.calls[1][1]
    # The bad draft was not cached: a second call reads the good one and asks nothing.
    assert generate_pitch(src, fake) == pitch
    assert len(fake.calls) == 2


def test_number_word_is_retried_and_never_cached() -> None:
    src = offer_source(sample_offer(), "Org", None)
    fake = FakeClient([draft("Oferta", "Vă propunem trei creatori"), draft("Oferta", "{creators}")])
    pitch = generate_pitch(src, fake)
    assert pitch.body == "Alpha"
    assert len(fake.calls) == 2
    assert "number word" in fake.calls[1][1]


def test_unknown_spend_and_views_are_left_out() -> None:
    campaign = sample_campaign().model_copy(update={"total_views": 0, "est_spend_eur": 0.0})
    facts = campaign_source(campaign, "Glovo", None, "Org").facts
    assert "total_views" not in facts
    assert "estimated_competitor_spend_eur" not in facts
    assert "est_spend_eur" not in facts


def test_pitch_uses_the_prompt_and_facts() -> None:
    fake = FakeClient([draft("Subiect", "Corp")])
    src = offer_source(sample_offer(), "Org", None)
    generate_pitch(src, fake)
    [(system, user)] = fake.calls
    assert "Never" in system and "{key}" in system
    assert "estimated" in system and "tier1_total_eur" not in system
    assert json.loads(user) == {"facts": src.facts}


# --- "Pitch this brand" and the named-person notice (#114) --------------------------------


def contact(kind: str = "person", status: str = "unverified") -> BrandContact:
    return BrandContact.model_validate(
        {
            "id": 1,
            "brand": "Wolt",
            "handles": [],
            "value": "ana@wolt.com",
            "channel": "email",
            "kind": kind,
            "source_url": "https://wolt.com/ro/press",
            "found_at": "2026-12-12",
            "status": status,
        }
    )


def test_same_brand_source_has_no_competitor_facts() -> None:
    campaign = sample_campaign()
    own = sample_opportunity().model_copy(
        update={"brand": "Wolt", "kind": "same_brand", "est_budget_eur": 12_400.0}
    )
    src = same_brand_source(campaign, own, "Org")
    assert src.facts["pitch_kind"] == "same_brand"
    assert src.facts["brand"] == "Wolt"
    assert src.facts["creators"] == "Ana, Bogdan"
    assert src.facts["angle"] == "Mâncare livrată noaptea"
    assert src.facts["total_views"] == "700.000"
    assert src.facts["budget_eur"] == fmt_eur(12_400.0)
    assert "competitor_brand" not in src.facts
    assert "estimated_competitor_spend_eur" not in src.facts
    assert src.evidence_bullets == campaign_evidence_bullets(campaign)
    no_views = campaign.model_copy(update={"total_views": 0})
    assert "total_views" not in same_brand_source(no_views, None, "Org").facts
    assert "budget_eur" not in same_brand_source(campaign, None, "Org").facts


def test_person_notice_text() -> None:
    assert person_notice(contact()) == (
        "I found your address on https://wolt.com/ro/press. Reply 'stop' and I won't write again."
    )


def test_notice_for_a_named_person_even_when_verified() -> None:  # review S7
    assert person_notice(contact(status="verified")) == person_notice(contact())


def test_no_notice_for_generic_or_agency() -> None:
    assert person_notice(None) is None
    assert person_notice(contact(kind="generic")) is None
    assert person_notice(contact(kind="agency")) is None


def test_with_notice_appends_a_paragraph() -> None:
    pitch = PitchEmail(subject="S", body="Salut.", evidence_bullets=[])
    out = with_notice(pitch, contact())
    assert out.body == "Salut.\n\n" + str(person_notice(contact()))
    generic = with_notice(pitch, contact(kind="generic"))
    assert generic.body == pitch.body
    assert generic.contact == contact(kind="generic")


def test_with_notice_keeps_the_contact() -> None:  # #37: the modal's To line
    pitch = PitchEmail(subject="S", body="Salut.", evidence_bullets=[])
    assert with_notice(pitch, contact()).contact == contact()
    assert with_notice(pitch, None).contact is None


def test_offer_facts_use_the_saved_edits() -> None:
    offer = sample_offer().model_copy(update={"edits": {1: CreatorEdit(included=False)}})
    facts = offer_source(offer, "Test Org", None).facts
    assert facts["creators"] == ""
    assert facts["creator_count"] == "0"
    assert facts["tier1_total_eur"] == "0 €"
    bullets = offer_source(offer, "Test Org", None).evidence_bullets
    assert bullets == []


def test_floor_spend_is_left_out_of_the_pitch_facts() -> None:  # review I3 (#186)
    campaign = sample_campaign().model_copy(update={"spend_is_floor": True})
    opportunity = sample_opportunity().model_copy(update={"budget_is_floor": True})
    for facts in (
        campaign_source(campaign, "Glovo", opportunity, "Org").facts,
        same_brand_source(campaign, opportunity, "Org").facts,
    ):
        assert "estimated_competitor_spend_eur" not in facts
        assert "budget_eur" not in facts
    real = campaign_source(sample_campaign(), "Glovo", sample_opportunity(), "Org").facts
    assert real["estimated_competitor_spend_eur"] == "12.400 €"
    assert real["budget_eur"] == fmt_eur(25_000.0)
