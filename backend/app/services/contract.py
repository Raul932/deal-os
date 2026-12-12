"""The contract draft of a deal (#131): a printable document built from the saved offer. Every
figure is the offer's own (`offers.current_creators`, `offers.current_total`,
`offers.shared_offer`), so the draft's total equals the deal page's to the cent. One price per
creator: no per-deliverable prices. No e-signature: the draft carries "Draft, not signed" and
blank signature lines on the page."""

from app.models.schemas import ContractCreator, ContractDraft, ContractExtra, Offer
from app.services import offers

_EXCLUSIVITY_NAMES = {"3_months": "3 months", "6_months": "6 months"}


def _words(items: list[str]) -> str:
    """The items as a sentence says them: "A", "A and B", "A, B and C"."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def exclusivity_line(offer: Offer) -> str | None:
    """The exclusivity set on the deal ("Exclusivity: 3 months. The creators take no paid work
    for Coca-Cola in this period."); else the brief's cooldown ("No paid work for Coca-Cola in
    the 60 days before publication."); else None."""
    competitors = _words(offer.competitors)
    if offer.terms.exclusivity != "none":
        length = _EXCLUSIVITY_NAMES[offer.terms.exclusivity]
        rivals = competitors or "competing brands"
        return f"Exclusivity: {length}. The creators take no paid work for {rivals} in this period."
    if competitors:
        return (
            f"No paid work for {competitors} in the {offer.cooldown_days} days before publication."
        )
    return None


def _extras(offer: Offer) -> list[ContractExtra]:
    """The Tier 2 slots and owned events, at their prices (never surcharged)."""
    slots = [
        ContractExtra(
            label=f"{s.production_title} · scene {s.scene_number}",
            detail=s.scene_heading
            + (f" · {s.integration_level} placement" if s.integration_level else ""),
            price_eur=s.value_eur,
        )
        for s in offer.tier2.slots
    ]
    assets = [
        ContractExtra(label=a.name, detail=a.description or None, price_eur=a.price_eur)
        for a in offer.tier2.internal_assets
    ]
    return [*slots, *assets]


def contract_draft(offer: Offer, organization: str) -> ContractDraft:
    """The draft of the saved offer: the included creators with their deliverables and price
    (terms in), the total, the timeline, the mandatory messages, the set terms and the
    exclusivity or cooldown line, and the client's answer. The Tier 2 extras and the Tier 2
    total only when the client accepted "Creators and Tier 2 extras"; else the total is
    `current_total`, the deal page's."""
    shared = offers.shared_offer(offer, organization)
    answer = offer.answer
    with_tier2 = answer is not None and answer.kind == "accepted" and answer.tier == "tier2"
    return ContractDraft(
        offer_id=offer.id,
        organization=organization,
        brand=offer.brand,
        saved_at=offer.updated_at or offer.created_at,
        creators=[
            ContractCreator(name=c.name, deliverables=c.deliverables, price_eur=c.price_eur)
            for c in shared.creators
        ],
        extras=_extras(offer) if with_tier2 else [],
        total_eur=shared.tier2_total_eur if with_tier2 else offers.current_total(offer),
        timeline=offer.parsed_brief.timeline,
        mandatory_messages=offer.parsed_brief.mandatory_messages,
        term_lines=offers.term_lines(offer.terms),
        exclusivity_line=exclusivity_line(offer),
        answer=answer,
    )
