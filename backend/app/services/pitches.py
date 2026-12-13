"""Pitch emails to a brand, built from an offer or a Radar campaign (#35). The strong model
writes the words around `{key}` placeholders and never a digit; the backend fills in every
number from the source and builds the evidence bullets itself, so every number in a pitch
equals the source (AC-10). This module only returns text: nothing here sends a pitch."""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel

from app.models.schemas import BrandContact, Campaign, Offer, Opportunity, PitchEmail
from app.services.llm import LlmValidationError, ModelClient, call_llm
from app.services.offers import current_creators, current_total

PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
DIGIT = re.compile(r"\d")

# Number words (Romanian and English) are unsourced numbers just like digits, so the free text
# may not contain them: every quantity must be a `{key}` (AC-10). Kept short on purpose: the
# small numbers the model reaches for, plus the magnitude words. Whole words, any case, with or
# without Romanian diacritics. "una" also means "one of" in Romanian: a false positive costs a
# retry, which is cheaper than a wrong number in a pitch. "nouă" (nine) is left out because
# "nouă" / "noua" mean "new" far more often.
NUMBER_WORDS = (
    "unu una doi doua două trei patru cinci sase șase sapte șapte opt zece "
    "suta sută sute mie mii milion milioane dublu triplu jumatate jumătate "
    "one two three four five six seven eight nine ten hundred thousand million"
).split()
NUMBER_WORD = re.compile(r"(?<!\w)(?:" + "|".join(NUMBER_WORDS) + r")(?!\w)", re.IGNORECASE)


class PitchDraft(BaseModel):
    """LLM schema: the email's subject and body, with `{key}` placeholders for every fact."""

    subject: str
    body: str


def check_draft(draft: PitchDraft, keys: Iterable[str]) -> None:
    """Rejects a draft that has a placeholder outside `keys`, a malformed brace, a digit or a
    number word. Passed to `call_llm` as `check`, so a bad draft is retried, never cached."""
    allowed = set(keys)
    for text in (draft.subject, draft.body):
        unknown = sorted({k for k in PLACEHOLDER.findall(text) if k not in allowed})
        if unknown:
            raise ValueError(f"unknown placeholder {{{unknown[0]}}}: use only {sorted(allowed)}")
        rest = PLACEHOLDER.sub("", text)
        if "{" in rest or "}" in rest:
            raise ValueError("malformed placeholder: write {key} in lowercase, with no spaces")
        if DIGIT.search(rest):
            raise ValueError("digits are not allowed: write a {key} placeholder from the facts")
        if word := NUMBER_WORD.search(rest):
            raise ValueError(
                f"number word {word.group(0)!r} is not allowed: write a {{key}} placeholder"
            )


@dataclass(frozen=True)
class PitchSource:
    """The facts the model may use, already formatted, and the evidence lines it never sees
    rewritten."""

    facts: dict[str, str]
    evidence_bullets: list[str]


def fmt_int(value: int) -> str:
    """`400000` -> `400.000`."""
    return f"{value:,}".replace(",", ".")


def fmt_eur(value: float) -> str:
    """`12400.0` -> `12.400 €`, rounded to whole euros."""
    return f"{fmt_int(round(value))} €"


def fmt_date(value: date) -> str:
    """`2026-12-01` -> `01.12.2026`."""
    return value.strftime("%d.%m.%Y")


def campaign_evidence_bullets(campaign: Campaign) -> list[str]:
    """One line per ledger row, its link copied unchanged."""
    return [
        f"{e.creator_name} · {fmt_date(e.posted_at.date())} · {e.evidence_url}"
        for e in campaign.evidence
    ]


def offer_source(offer: Offer, sender: str, campaign: Campaign | None) -> PitchSource:
    """Facts from an offer's included tier-1 creators and total, saved edits applied. The
    evidence is the source campaign's rows when the offer came from one, else one line per
    included creator."""
    included = [c for c in current_creators(offer) if c.included]
    facts = {
        "sender": sender,
        "brand": offer.brand,
        "category": offer.category,
        "creators": ", ".join(c.name for c in included),
        "creator_count": str(len(included)),
        "combined_median_views": fmt_int(sum(c.median_views_10 for c in included)),
        "tier1_total_eur": fmt_eur(current_total(offer)),
        "tier2_total_eur": fmt_eur(offer.tier2.total_eur),
        "cooldown_days": str(offer.cooldown_days),
    }
    bullets = (
        campaign_evidence_bullets(campaign)
        if campaign is not None
        else [f"{c.name} · {fmt_int(c.median_views_10)} vizualizări mediane" for c in included]
    )
    return PitchSource(facts, bullets)


def campaign_source(
    campaign: Campaign, target_brand: str, opportunity: Opportunity | None, sender: str
) -> PitchSource:
    """Facts from a competitor's campaign, pitched to `target_brand`; the opportunity's budget
    is a fact only when there is one."""
    facts = {
        "sender": sender,
        "competitor_brand": campaign.brand,
        "brand": target_brand,
        "category": campaign.category,
        "creators": ", ".join(c.name for c in campaign.creators),
        "creator_count": str(len(campaign.creators)),
        "first_seen": fmt_date(campaign.first_seen),
        "last_seen": fmt_date(campaign.last_seen),
        "angle": campaign.angle_summary,
        "key_messages": "; ".join(campaign.key_messages),
    }
    # An unknown figure is stored as 0: leave it out rather than let the email quote 0.
    if campaign.total_views:
        facts["total_views"] = fmt_int(campaign.total_views)
    # A budget-tier floor is no measured spend: leave it out, as when it was unknown (#158).
    if campaign.est_spend_eur and not campaign.spend_is_floor:
        facts["estimated_competitor_spend_eur"] = fmt_eur(campaign.est_spend_eur)
    if (
        opportunity is not None
        and opportunity.est_budget_eur is not None
        and not opportunity.budget_is_floor
    ):
        facts["budget_eur"] = fmt_eur(opportunity.est_budget_eur)
    return PitchSource(facts, campaign_evidence_bullets(campaign))


def same_brand_source(
    campaign: Campaign, opportunity: Opportunity | None, sender: str
) -> PitchSource:
    """Facts for pitching the campaign brand itself (#114): its own campaign and the budget
    the sender proposes for its next wave. No competitor facts: the creators are the brand's
    own partners, not a rival's."""
    facts = {
        "sender": sender,
        "pitch_kind": "same_brand",
        "brand": campaign.brand,
        "category": campaign.category,
        "creators": ", ".join(c.name for c in campaign.creators),
        "creator_count": str(len(campaign.creators)),
        "first_seen": fmt_date(campaign.first_seen),
        "last_seen": fmt_date(campaign.last_seen),
        "angle": campaign.angle_summary,
        "key_messages": "; ".join(campaign.key_messages),
    }
    if campaign.total_views:
        facts["total_views"] = fmt_int(campaign.total_views)
    if opportunity is not None and opportunity.est_budget_eur and not opportunity.budget_is_floor:
        facts["budget_eur"] = fmt_eur(opportunity.est_budget_eur)
    return PitchSource(facts, campaign_evidence_bullets(campaign))


NOTICE = "I found your address on {source_url}. Reply 'stop' and I won't write again."


def person_notice(contact: BrandContact | None) -> str | None:
    """The transparency line for a named person whose address we found ourselves (GDPR): for
    every `person` contact, verified or not (verified only means the address works)."""
    if contact is None or contact.kind != "person":
        return None
    return NOTICE.format(source_url=contact.source_url)


def with_notice(pitch: PitchEmail, contact: BrandContact | None) -> PitchEmail:
    """The pitch with its best contact (the modal's To line, #37) and, for a named person, the
    notice as its last paragraph, added by code and never by the model."""
    notice = person_notice(contact)
    body = pitch.body if notice is None else f"{pitch.body}\n\n{notice}"
    return pitch.model_copy(update={"body": body, "contact": contact})


def fill(text: str, facts: Mapping[str, str]) -> str:
    """Replaces every `{key}` with its fact. An unknown key is a model error, not a crash."""

    def value(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in facts:
            raise LlmValidationError(f"pitch_email: unknown placeholder {{{key}}}")
        return facts[key]

    return PLACEHOLDER.sub(value, text)


def generate_pitch(source: PitchSource, client: ModelClient) -> PitchEmail:
    """Asks the strong model for a placeholder draft and fills it from the source."""
    user = json.dumps({"facts": source.facts}, ensure_ascii=False, sort_keys=True)
    draft = call_llm(
        "pitch_email",
        user,
        PitchDraft,
        "strong",
        client=client,
        check=lambda d: check_draft(d, source.facts),
    )
    return PitchEmail(
        subject=fill(draft.subject, source.facts),
        body=fill(draft.body, source.facts),
        evidence_bullets=list(source.evidence_bullets),
    )
