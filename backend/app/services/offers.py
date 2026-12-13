"""Offers saved by a run, always read inside one organization. The tiers, `excluded` and the
parsed brief are stored as JSON; the row keeps `total_eur` (Tier 1's total with the saved
edits) for listings.

A deal is an offer. The run's tiers are never rewritten: saved edits are overrides on the
editable Tier 1 creators, repriced here through `pricing`; the deal terms (#131), saved in
`terms_json`, multiply every editable creator's price. The client's answer on the link (#131)
is saved in `answer_json`; an accept sets the deal Won, and a Won deal takes no edits or terms.
Its landing page (`landing_url`) may still be set: each included creator's promo code and
tracked link are computed from it when the offer is read, and the proof reports of the creators'
published posts (`proof_reports`, written by `services/proof.py`) are read with it.
The "built" event is computed from the offer; the other events are rows of `offer_events`."""

import hashlib
import json
import secrets
import sqlite3
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from datetime import datetime

from pydantic import TypeAdapter

from app.config import load_pricing
from app.models.schemas import (
    AcceptTier,
    Audience,
    ClientAnswer,
    ClientAnswerRequest,
    CreatorEdit,
    CreatorTracking,
    DealTerms,
    Deliverable,
    DeliverableFormat,
    FunnelStage,
    LineRoles,
    Offer,
    OfferCreator,
    OfferEvent,
    OfferEventKind,
    OfferPatch,
    OfferReach,
    OfferRun,
    OfferSummary,
    OfferTier,
    ParsedBrief,
    ProofReport,
    SharedAudience,
    SharedConcept,
    SharedCreator,
    SharedDeliverable,
    SharedOffer,
    SharedSlot,
    Slot,
    TermLine,
    TermOptions,
)
from app.services import funnel, holds, pricing, tracking
from app.services.orgs import brand_key, fold
from app.services.platforms import main_platform

_CREATORS = TypeAdapter(list[OfferCreator])
_EDITS = TypeAdapter(dict[int, CreatorEdit])
_EXCLUSIVITY_NAMES = {"3_months": "3 months", "6_months": "6 months"}

_STATUS_NAMES = {"draft": "Draft", "sent": "Sent", "won": "Won", "lost": "Lost"}
_SOURCE_NAMES = {"brief": "a brief", "radar": "the Radar", "production": "a production"}


class EditError(ValueError):
    """Saved edits the offer cannot take: a creator that is not editable, a price of the
    wrong kind, any edit or term on a Won deal, or a landing page that is not an http or https
    link. Nothing is saved."""


class AnswerError(ValueError):
    """The client link is closed (answered, Won, Lost, archived, or no creator in the offer):
    the answer is refused and nothing is saved (409)."""


class AnswerChangedError(ValueError):
    """The offer changed since the client opened the link: the shown total is not the current one
    (409). Nothing is saved."""


class AnswerTierError(ValueError):
    """An accept of the Tier 2 extras on an offer that has none (422). Nothing is saved."""


CHANGED_SINCE_OPENED = "The offer changed since you opened it. Please reload."
WON_LOCKED = "The deal is Won: set the status back to Sent or Draft to change it"
BAD_LANDING = "The landing page must be an http or https link"
_TIER_NAMES: dict[AcceptTier, str] = {
    "tier1": "Creators only",
    "tier2": "Creators and Tier 2 extras",
}


def _eur(x: float) -> str:
    return f"€{x:,.2f}"


def save_offer(conn: sqlite3.Connection, org_id: int, offer: Offer) -> Offer:
    """Inserts the offer and commits. `offer.id` and `offer.share_token` are ignored: the
    returned offer carries the new id and a fresh token, as `get_offer` reads it back."""
    token = secrets.token_urlsafe(16)
    if offer.source == "radar" and offer.source_campaign_id is not None:
        if not conn.in_transaction:
            # The write lock keeps a scan from deleting the campaign between check and insert.
            conn.execute("BEGIN IMMEDIATE")
        still_there = conn.execute(
            "SELECT 1 FROM opportunities o JOIN campaigns c ON c.id = o.campaign_id"
            " WHERE c.id = ? AND c.org_id = ? AND c.is_current = 1 AND o.brand = ? LIMIT 1",
            (offer.source_campaign_id, org_id, offer.brand),
        ).fetchone()
        if still_there is None:
            conn.rollback()
            raise LookupError(
                "The rival campaign changed while the offer was being built (a radar scan"
                " replaced it); run the build again"
            )
    cur = conn.execute(
        "INSERT INTO offers (org_id, source, brand, category, competitors_json, cooldown_days,"
        " excluded_json, source_campaign_id, parsed_brief_json, tier1_json, tier2_json,"
        " total_eur, share_token, created_at, selection_note, terms_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            org_id,
            offer.source,
            offer.brand,
            offer.category,
            json.dumps(offer.competitors),
            offer.cooldown_days,
            _CREATORS.dump_json(offer.excluded).decode(),
            offer.source_campaign_id,
            offer.parsed_brief.model_dump_json(),
            offer.tier1.model_dump_json(),
            offer.tier2.model_dump_json(),
            offer.tier1.total_eur,
            token,
            offer.created_at.isoformat(),
            offer.selection_note,
            _terms_json(offer.terms, _factor_map(offer.terms)),
        ),
    )
    conn.commit()
    assert cur.lastrowid is not None
    saved = offer.model_copy(
        update={
            "term_factors": _factor_map(offer.terms),
            "id": cur.lastrowid,
            "share_token": token,
            "status": "draft",
            "edits": {},
            "updated_at": None,
            "archived_at": None,
            "answer": None,
            "landing_url": None,
            "proofs": [],
        }
    )
    return saved.model_copy(
        update={
            "events": [built_event(saved)],
            "current_total": current_total(saved),
            "term_lines": term_lines(saved),
            "term_options": term_options(saved),
            "reach": reach_of(saved),
            "roles": line_roles(saved, conn),
            "tracking": tracking_of(saved),
        }
    )


def find_radar_offer(
    conn: sqlite3.Connection, org_id: int, campaign_id: int, brand: str
) -> int | None:
    """The id of the newest radar offer built for this rival campaign and counter brand."""
    row = conn.execute(
        "SELECT id FROM offers WHERE org_id = ? AND source = 'radar' AND source_campaign_id = ?"
        " AND brand = ? AND archived_at IS NULL ORDER BY id DESC LIMIT 1",
        (org_id, campaign_id, brand),
    ).fetchone()
    return row["id"] if row else None


def _offer(row: sqlite3.Row) -> Offer:
    """The offer of a row, without its events."""
    terms, factors = _read_terms(row["terms_json"])
    return Offer(
        id=row["id"],
        source=row["source"],
        brand=row["brand"],
        category=row["category"],
        created_at=row["created_at"],
        parsed_brief=ParsedBrief.model_validate_json(row["parsed_brief_json"]),
        competitors=json.loads(row["competitors_json"]),
        cooldown_days=row["cooldown_days"],
        tier1=OfferTier.model_validate_json(row["tier1_json"]),
        tier2=OfferTier.model_validate_json(row["tier2_json"]),
        excluded=_CREATORS.validate_json(row["excluded_json"]),
        share_token=row["share_token"],
        source_campaign_id=row["source_campaign_id"],
        status=row["status"],
        edits=_EDITS.validate_json(row["edits_json"]),
        updated_at=row["updated_at"],
        archived_at=row["archived_at"],
        selection_note=row["selection_note"],
        terms=terms,
        term_factors=factors,
        answer=(
            ClientAnswer.model_validate_json(row["answer_json"]) if row["answer_json"] else None
        ),
        landing_url=row["landing_url"],
    )


def get_offer(conn: sqlite3.Connection, org_id: int, offer_id: int) -> Offer | None:
    """The offer if it belongs to the organization, else None. Its events are the computed
    "built" event, then the stored ones in order."""
    row = conn.execute(
        "SELECT * FROM offers WHERE id = ? AND org_id = ?", (offer_id, org_id)
    ).fetchone()
    if row is None:
        return None
    offer = _offer(row)
    stored = [
        OfferEvent(at=r["at"], kind=r["kind"], detail=r["detail"])
        for r in conn.execute(
            "SELECT at, kind, detail FROM offer_events WHERE offer_id = ? ORDER BY id",
            (offer_id,),
        )
    ]
    slot_states = holds.offer_slot_states(
        conn, org_id, offer_id, [slot.id for slot in offer.tier2.slots]
    )
    return offer.model_copy(
        update={
            "events": [built_event(offer), *stored],
            "current_total": current_total(offer),
            "slot_states": slot_states,
            "term_lines": term_lines(offer),
            "term_options": term_options(offer),
            "reach": reach_of(offer),
            "roles": line_roles(offer, conn),
            "tracking": tracking_of(offer),
            "proofs": proofs_of(conn, offer_id),
        }
    )


# --- Campaign results -----------------------------------------------------------------------


def tracking_of(offer: Offer) -> list[CreatorTracking]:
    """Each included current creator's promo code and tracked link (#131), in offer order. The
    codes are made over every editable creator of the deal, so switching one in or out never
    changes another's code; the link is None without a landing page."""
    editable = current_creators(offer)
    codes = tracking.promo_codes(offer.id, [(c.creator_id, c.name) for c in editable])
    sources = tracking.utm_sources([(c.creator_id, c.name) for c in editable])
    landing = offer.landing_url
    return [
        CreatorTracking(
            creator_id=c.creator_id,
            name=c.name,
            code=codes[c.creator_id],
            link=(
                tracking.tracked_link(landing, offer.brand, offer.id, c.name, sources[c.creator_id])
                if landing
                else None
            ),
        )
        for c in editable
        if c.included
    ]


def proofs_of(conn: sqlite3.Connection, offer_id: int) -> list[ProofReport]:
    """The stored proof reports of the offer, the oldest check first."""
    rows = conn.execute(
        "SELECT report_json FROM proof_reports WHERE offer_id = ? ORDER BY checked_at, creator_id",
        (offer_id,),
    ).fetchall()
    return [ProofReport.model_validate_json(r["report_json"]) for r in rows]


# --- Funnel roles ---------------------------------------------------------------------------


def line_roles(offer: Offer, conn: sqlite3.Connection | None = None) -> LineRoles:
    """The funnel role of every line of the offer (#131), from `config/funnel.yaml`: each
    creator of both tiers and `excluded` by its stored `main_platform`, else (an offer saved
    before deliverables, or a creator stored without one) by `platforms.main_platform` read
    from `conn` (a creator with no indexed posts has no role: never guessed from a handle); each
    slot of both tiers by its integration level; each owned event or track by its kind. A line
    with no role is left out. Shown only: no score, price or order reads it."""
    creators: dict[int, FunnelStage] = {}
    for c in [*offer.tier1.creators, *offer.tier2.creators, *offer.excluded]:
        if c.creator_id in creators:
            continue
        platform = c.main_platform
        if platform is None and conn is not None:
            platform = main_platform(conn, c.creator_id)
        role = funnel.creator_role(platform)
        if role is not None:
            creators[c.creator_id] = role
    slots: dict[int, FunnelStage] = {}
    assets: dict[str, FunnelStage] = {}
    for tier in (offer.tier1, offer.tier2):
        for slot in tier.slots:
            slot_role = funnel.slot_role(slot.integration_level)
            if slot_role is not None:
                slots[slot.id] = slot_role
        for asset in tier.internal_assets:
            asset_role = funnel.asset_role(asset.kind)
            if asset_role is not None:
                assets[asset.id] = asset_role
    return LineRoles(creators=creators, slots=slots, assets=assets)


# --- Saved edits ----------------------------------------------------------------------------


def _is_premium(creator: OfferCreator) -> bool:
    """A base-fee creator: only one whose price build says so (an offer saved before #117 has
    no build, and its creators take CPM edits)."""
    return creator.price_build is not None and creator.price_build.mode == "premium"


def editable_creators(offer: Offer) -> list[OfferCreator]:
    """Tier 1 creators that are not hard-blocked and not excluded, in offer order."""
    excluded = {c.creator_id for c in offer.excluded}
    return [
        c
        for c in offer.tier1.creators
        if c.severity != "hard_block" and c.creator_id not in excluded
    ]


def blocked_count(offer: Offer) -> int:
    """Hard-blocked Tier 1 creators and excluded ones, each creator counted once."""
    ids = {c.creator_id for c in offer.tier1.creators if c.severity == "hard_block"}
    ids.update(c.creator_id for c in offer.excluded)
    return len(ids)


# Deliverable formats as the activity names them (#131); `frontend/lib/deliverables.ts` holds
# the same labels.
_FORMAT_NAMES: dict[DeliverableFormat, str] = {
    "youtube_integration": "YouTube integration",
    "youtube_dedicated": "Dedicated YouTube video",
    "youtube_short": "YouTube Short",
    "tiktok_video": "TikTok video",
    "instagram_reel": "Instagram Reel",
    "instagram_story_set": "Instagram Story set",
    "package": "Standard package",
}

PackageLine = tuple[DeliverableFormat, int, float]  # (format, quantity, share)


def package_of(creator: OfferCreator, edit: CreatorEdit | None) -> list[PackageLine]:
    """What the creator's price buys, as (format, quantity, share) lines with quantity > 0, in
    `creator.formats` order: the edit's quantities, else the run's `deliverables`; a creator
    with none (an offer saved before deliverables) gets one standard package."""
    if edit is not None and edit.deliverables is not None:
        return [
            (f.format, edit.deliverables[f.format], f.share)
            for f in creator.formats
            if edit.deliverables.get(f.format, 0) > 0
        ]
    if creator.deliverables:
        return [(d.format, d.quantity, d.share) for d in creator.deliverables if d.quantity > 0]
    return [("package", 1, 1.0)]


def _creator_price(creator: OfferCreator, edit: CreatorEdit | None) -> float:
    """The price of one post in the main format: a new fee through `offer_price` with the
    run's multipliers, a new CPM through `creator_price`, otherwise the run's price."""
    if edit is None:
        return creator.price_eur
    build = creator.price_build
    if edit.fee_eur is not None and build is not None and edit.fee_eur != build.base_eur:
        return pricing.offer_price(edit.fee_eur, build.category_factor, build.partner_factor)
    if edit.cpm_eur is not None and edit.cpm_eur != creator.cpm_eur:
        return pricing.creator_price(creator.median_views_10, edit.cpm_eur)
    return creator.price_eur


def current_price(
    creator: OfferCreator, edit: CreatorEdit | None, factors: Sequence[float] = ()
) -> float:
    """The creator's price with the edit and the deal terms: the creator price (a new fee or
    CPM, else the run's), then `package_total` over `package_of`, then × the factors of the
    set terms (`apply_terms`). The run's package with no terms costs the creator price."""
    price = _creator_price(creator, edit)
    package = pricing.package_total(
        price, ((share, qty) for _, qty, share in package_of(creator, edit))
    )
    return pricing.apply_terms(package, factors)


def _factor_map(terms: DealTerms, saved: Mapping[str, float] | None = None) -> dict[str, float]:
    return pricing.term_factor_map(terms.exclusivity, terms.usage_rights, terms.peak_season, saved)


def _terms_json(terms: DealTerms, factors: Mapping[str, float]) -> str:
    """`terms_json`: the terms and, with them, the factor each set term had when it was set."""
    return json.dumps({**terms.model_dump(), "factors": dict(factors)})


def _read_terms(raw: str) -> tuple[DealTerms, dict[str, float]]:
    """The terms and the factors saved with them. An offer saved with names only has no
    factors: its terms price at the config's."""
    data = json.loads(raw)
    factors = data.pop("factors", {})
    return DealTerms.model_validate(data), {k: float(v) for k, v in factors.items()}


def _kept_factors(before: Offer, terms: DealTerms) -> dict[str, float]:
    """The factors of `terms` once saved over `before`'s: a term that did not change keeps the
    factor it was saved with, a term newly set (or changed) takes the config's."""
    kept = {
        key: factor
        for key, factor in before.term_factors.items()
        if (key == "exclusivity" and terms.exclusivity == before.terms.exclusivity)
        or (key == "usage_rights" and terms.usage_rights == before.terms.usage_rights)
        or (key == "peak_season" and terms.peak_season == before.terms.peak_season)
    }
    return _factor_map(terms, kept)


def term_lines(offer: Offer) -> list[TermLine]:
    """The set terms with the factors saved with the deal, in `pricing.term_lines` order."""
    t = offer.terms
    lines = pricing.term_lines(
        t.exclusivity, t.usage_rights, t.peak_season, saved=offer.term_factors
    )
    return [TermLine(label=label, factor=factor) for label, factor in lines]


def term_factors(offer: Offer) -> list[float]:
    """The factors of the set terms, the multipliers on every creator's price."""
    return [line.factor for line in term_lines(offer)]


def term_options(offer: Offer | None = None) -> TermOptions:
    """Every configured term factor, for the deal page's terms panel. The terms the deal has
    set show the factor saved with them."""
    cfg = load_pricing().deal_terms
    options = TermOptions(
        exclusivity=dict(cfg.exclusivity),
        usage_rights=cfg.usage_rights,
        peak_season=cfg.peak_season,
    )
    if offer is not None:
        saved = offer.term_factors
        if offer.terms.exclusivity != "none" and "exclusivity" in saved:
            options.exclusivity[offer.terms.exclusivity] = saved["exclusivity"]
        if offer.terms.usage_rights and "usage_rights" in saved:
            options.usage_rights = saved["usage_rights"]
        if offer.terms.peak_season and "peak_season" in saved:
            options.peak_season = saved["peak_season"]
    return options


def _deliverables(price_eur: float, package: list[PackageLine]) -> list[Deliverable]:
    """The package's lines priced from the creator price: unit = price × share, to cents."""
    lines: list[Deliverable] = []
    for fmt, quantity, share in package:
        unit = pricing.deliverable_unit(price_eur, share)
        total = pricing.package_total(price_eur, [(share, quantity)])
        lines.append(
            Deliverable(format=fmt, quantity=quantity, share=share, unit_eur=unit, total_eur=total)
        )
    return lines


def current_creators(offer: Offer) -> list[OfferCreator]:
    """The editable creators with the saved edits and the deal terms applied (included, CPM,
    price and the priced deliverables). Bench creators carry the terms too. The deliverables
    are priced before the terms, and the CPM is the creator price's, one post in the main
    format."""
    factors = term_factors(offer)
    result: list[OfferCreator] = []
    for creator in editable_creators(offer):
        edit = offer.edits.get(creator.creator_id)
        unit_price = _creator_price(creator, edit)
        package = package_of(creator, edit)
        update: dict[str, object] = {
            "price_eur": current_price(creator, edit, factors),
            "deliverables": _deliverables(unit_price, package),
        }
        if edit is not None:
            if edit.fee_eur is not None:
                cpm = pricing.effective_cpm(unit_price, creator.median_views_10)
            elif edit.cpm_eur is not None:
                cpm = edit.cpm_eur
            else:
                cpm = creator.cpm_eur
            update |= {"included": edit.included, "cpm_eur": cpm}
        result.append(creator.model_copy(update=update))
    return result


def current_total(offer: Offer) -> float:
    """Tier 1's total with the saved edits and terms: the included creators' prices."""
    return pricing.offer_total(c.price_eur for c in current_creators(offer) if c.included)


def _reach(included: Sequence[OfferCreator]) -> OfferReach:
    """The reach of these included current creators: each one's median views per post × the posts
    in its package, summed, and their total over those views."""
    views = pricing.projected_views(
        pricing.package_views(
            c.median_views_10, pricing.package_posts(d.quantity for d in c.deliverables)
        )
        for c in included
    )
    total = pricing.offer_total(c.price_eur for c in included)
    return OfferReach(
        projected_views=views,
        cpm_eur=pricing.offer_cpm(total, views),
        high_cpm_ratio=load_pricing().selection.high_cpm_ratio,
    )


def reach_of(offer: Offer) -> OfferReach:
    """The offer's projected views and CPM (#131): the included creators with the saved edits
    and terms only, so a Tier 2 slot or owned event changes neither."""
    return _reach([c for c in current_creators(offer) if c.included])


def _normal_package(
    creator: OfferCreator, quantities: Mapping[DeliverableFormat, int]
) -> dict[DeliverableFormat, int] | None:
    """The package to save: the formats with quantity > 0 in `creator.formats` order, or None
    when it is the run's package. Raises `EditError` for a format the creator cannot deliver
    or a package with nothing in it."""
    offered = {f.format for f in creator.formats}
    for fmt in quantities:
        if fmt not in offered:
            raise EditError(f"{creator.name} cannot deliver {fmt}")
    limit = load_pricing().deliverables.max_quantity
    for fmt, quantity in quantities.items():
        if quantity > limit:
            raise EditError(f"{creator.name}: at most {limit} of {fmt}")
    package: dict[DeliverableFormat, int] = {
        f.format: quantities[f.format] for f in creator.formats if quantities.get(f.format, 0) > 0
    }
    if not package:
        raise EditError(f"{creator.name} needs at least one deliverable")
    run = {d.format: d.quantity for d in creator.deliverables if d.quantity > 0}
    return None if package == run else package


def normalize_edits(offer: Offer, edits: Mapping[int, CreatorEdit]) -> dict[int, CreatorEdit]:
    """The edits to save: a price or package equal to the run's is dropped, and an entry left
    with the run's `included`, no price and no package is dropped, so `{}` means untouched.
    Raises `EditError` for a creator that is not editable, a fee on a CPM creator, a CPM on a
    base-fee creator, both set, a format the creator cannot deliver, or an empty package."""
    by_id = {c.creator_id: c for c in editable_creators(offer)}
    result: dict[int, CreatorEdit] = {}
    for creator_id, edit in edits.items():
        creator = by_id.get(creator_id)
        if creator is None:
            raise EditError(f"{creator_id} cannot be edited in this offer")
        if edit.fee_eur is not None and edit.cpm_eur is not None:
            raise EditError(f"{creator.name}: send a fee or a CPM, not both")
        premium = _is_premium(creator)
        if edit.fee_eur is not None and not premium:
            raise EditError(f"{creator.name} is priced by CPM: send cpm_eur, not fee_eur")
        if edit.cpm_eur is not None and premium:
            raise EditError(f"{creator.name} has a base fee: send fee_eur, not cpm_eur")
        cpm = edit.cpm_eur if edit.cpm_eur != creator.cpm_eur else None
        base = creator.price_build.base_eur if creator.price_build is not None else None
        fee = edit.fee_eur if edit.fee_eur != base else None
        package = (
            _normal_package(creator, edit.deliverables) if edit.deliverables is not None else None
        )
        if edit.included == creator.included and cpm is None and fee is None and package is None:
            continue
        result[creator_id] = CreatorEdit(
            included=edit.included, cpm_eur=cpm, fee_eur=fee, deliverables=package
        )
    return result


def _package_text(package: list[PackageLine]) -> str:
    """The package as the activity says it: "1 × YouTube integration, 1 × YouTube Short"."""
    return ", ".join(f"{qty} × {_FORMAT_NAMES[fmt]}" for fmt, qty, _ in package)


def describe_edits(
    offer: Offer, before: Mapping[int, CreatorEdit], after: Mapping[int, CreatorEdit]
) -> str:
    """The "edited" event's detail: what changed from `before` to `after`, in offer order,
    and the new total."""
    total = _eur(current_total(offer.model_copy(update={"edits": dict(after)})))
    if not after and before:
        return f"Saved: back to the run's offer · total {total}"
    parts: list[str] = []
    for creator in editable_creators(offer):
        old, new = before.get(creator.creator_id), after.get(creator.creator_id)
        old_in = old.included if old else creator.included
        new_in = new.included if new else creator.included
        if old_in != new_in:
            parts.append(f"{creator.name} {'added' if new_in else 'removed'}")
        old_cpm = old.cpm_eur if old and old.cpm_eur is not None else creator.cpm_eur
        new_cpm = new.cpm_eur if new and new.cpm_eur is not None else creator.cpm_eur
        if old_cpm != new_cpm:
            parts.append(f"{creator.name} CPM {_eur(old_cpm)} → {_eur(new_cpm)}")
        if creator.price_build is not None and _is_premium(creator):
            base = creator.price_build.base_eur
            old_fee = old.fee_eur if old and old.fee_eur is not None else base
            new_fee = new.fee_eur if new and new.fee_eur is not None else base
            if old_fee != new_fee:
                parts.append(f"{creator.name} fee {_eur(old_fee)} → {_eur(new_fee)}")
        new_package = package_of(creator, new)
        if package_of(creator, old) != new_package:
            parts.append(f"{creator.name}: {_package_text(new_package)}")
    if not parts:
        return f"Saved · total {total}"
    return f"Saved: {' · '.join(parts)} · total {total}"


# --- History --------------------------------------------------------------------------------


def brief_key(offer: Offer) -> str:
    """The same brief gives the same key: source, rival campaign, brand, category, budget,
    ages, countries, the under-18 limit, the number of creators wanted, exclusions, competitors
    and cooldown days, order and case ignored."""
    brief = offer.parsed_brief
    parts = [
        offer.source,
        offer.source_campaign_id,
        brand_key(offer.brand),
        offer.category,
        brief.budget_eur,
        sorted(brief.target_age_bands),
        sorted(c.upper() for c in brief.target_countries),
        brief.max_under18_share,
        brief.creators_wanted,
        sorted(fold(e) for e in brief.exclusions),
        sorted(fold(c) for c in offer.competitors),
        offer.cooldown_days,
    ]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def built_event(offer: Offer) -> OfferEvent:
    fit = len(editable_creators(offer))
    creators = "1 creator fits" if fit == 1 else f"{fit} creators fit"
    source = _SOURCE_NAMES.get(offer.source, "a brief")
    return OfferEvent(
        at=offer.created_at,
        kind="built",
        detail=f"Offer built from {source}: {creators}, {blocked_count(offer)} blocked",
    )


def _summary(offer: Offer, earlier: list[Offer]) -> OfferSummary:
    included = [c for c in current_creators(offer) if c.included]
    reach = _reach(included)
    return OfferSummary(
        id=offer.id,
        source=offer.source,
        brand=offer.brand,
        category=offer.category,
        status=offer.status,
        created_at=offer.created_at,
        updated_at=offer.updated_at,
        archived_at=offer.archived_at,
        total_eur=pricing.offer_total(c.price_eur for c in included),
        budget_eur=offer.parsed_brief.budget_eur,
        included_count=len(included),
        blocked_count=blocked_count(offer),
        earlier_runs=[
            OfferRun(id=o.id, created_at=o.created_at, total_eur=current_total(o), status=o.status)
            for o in earlier
        ],
        projected_views=reach.projected_views,
        cpm_eur=reach.cpm_eur,
    )


def list_offers(
    conn: sqlite3.Connection, org_id: int, *, archived: bool = False
) -> list[OfferSummary]:
    """The organization's offers, newest first. Live ones are folded by `brief_key`: the
    newest run is the row and the others are its `earlier_runs`. Archived ones are not
    folded."""
    archived_sql = "IS NOT NULL" if archived else "IS NULL"
    rows = conn.execute(
        f"SELECT * FROM offers WHERE org_id = ? AND archived_at {archived_sql} ORDER BY id DESC",
        (org_id,),
    ).fetchall()
    offers = [_offer(r) for r in rows]
    if archived:
        return [_summary(o, []) for o in offers]
    groups: dict[str, list[Offer]] = {}
    for offer in offers:
        groups.setdefault(brief_key(offer), []).append(offer)
    return [_summary(runs[0], runs[1:]) for runs in groups.values()]


# --- Client view ----------------------------------------------------------------------------


def _shared_slot(slot: Slot, brand: str, role: FunnelStage | None) -> SharedSlot:
    # The Vault keeps every brand's previews for a slot: the client sees only its own.
    preview = next((p for p in slot.previews if brand_key(p.brand) == brand_key(brand)), None)
    return SharedSlot(
        production_title=slot.production_title,
        production_type=slot.production_type,
        scene_number=slot.scene_number,
        scene_heading=slot.scene_heading,
        integration_level=slot.integration_level,
        value_eur=slot.value_eur,
        preview_url=preview.image_url if preview else None,
        role=role,
    )


def _shared_audience(audience: Audience | None) -> SharedAudience | None:
    if audience is None:
        return None
    return SharedAudience(
        source=audience.source,
        age_band_shares=audience.age_band_shares,
        country_shares=audience.country_shares,
        language_mix=audience.language_mix,
        gender_shares=audience.gender_shares,
    )


def shared_offer(
    offer: Offer, organization: str, unavailable: AbstractSet[int] = frozenset()
) -> SharedOffer:
    """The client view: the creators included after the saved edits, at their saved prices
    (deal terms included), each with its deliverables, and one line per set term; Tier 2 adds
    the run's slots and owned events, never surcharged, to that Tier 1 total. The slots in
    `unavailable` (#144: gone, bought by another deal) are left out of Tier 2 and its total.
    Every line carries its funnel role from `offer.roles` (#131), next to the brief's stage, and
    its promo code and tracked link (#131, `tracking_of`)."""
    slots = [s for s in offer.tier2.slots if s.id not in unavailable]
    creators = [c for c in current_creators(offer) if c.included]
    tier1_total = pricing.offer_total(c.price_eur for c in creators)
    reach = _reach(creators)
    brief = offer.parsed_brief
    roles = offer.roles
    # The code and link are the client's only once the deal is Won: a deal still open, or one
    # the client turned down, has handed out nothing.
    tracked = {t.creator_id: t for t in tracking_of(offer)} if offer.status == "won" else {}
    return SharedOffer(
        organization=organization,
        brand=offer.brand,
        category=offer.category,
        created_at=offer.created_at,
        target_age_bands=brief.target_age_bands,
        target_countries=brief.target_countries,
        timeline=brief.timeline,
        objectives=brief.objectives,
        competitors=offer.competitors,
        cooldown_days=offer.cooldown_days,
        creators=[
            SharedCreator(
                name=c.name,
                entity_name=c.entity_name,
                avatar_url=c.avatar_url,
                median_views_10=c.median_views_10,
                audience=_shared_audience(c.audience),
                concepts=[
                    SharedConcept(title=k.title, hook=k.hook, format=k.format, beats=k.beats)
                    for k in c.concepts
                ],
                price_eur=c.price_eur,
                deliverables=[
                    SharedDeliverable(format=d.format, quantity=d.quantity) for d in c.deliverables
                ],
                role=roles.creators.get(c.creator_id),
                code=tracked[c.creator_id].code if c.creator_id in tracked else None,
                link=tracked[c.creator_id].link if c.creator_id in tracked else None,
            )
            for c in creators
        ],
        tier1_total_eur=tier1_total,
        slots=[_shared_slot(s, offer.brand, roles.slots.get(s.id)) for s in slots],
        internal_assets=[
            a.model_copy(update={"role": roles.assets.get(a.id)})
            for a in offer.tier2.internal_assets
        ],
        tier2_total_eur=pricing.offer_total(
            [
                tier1_total,
                *(s.value_eur for s in slots),
                *(a.price_eur for a in offer.tier2.internal_assets),
            ]
        ),
        term_lines=term_lines(offer),
        projected_views=reach.projected_views,
        cpm_eur=reach.cpm_eur,
        answer=offer.answer,
        can_answer=_can_answer(offer, creators),
        has_tier2=bool(slots or offer.tier2.internal_assets),
        objective_stage=brief.objective_stage,
        target_default=brief.target_default,
    )


def has_tier2(offer: Offer) -> bool:
    """The offer has Tier 2 extras (Vault slots or owned events) the client may accept."""
    return bool(offer.tier2.slots or offer.tier2.internal_assets)


def _can_answer(offer: Offer, included: Sequence[OfferCreator]) -> bool:
    """The link takes an answer: the deal is Draft or Sent, not archived, not answered, and has
    an included creator."""
    return (
        offer.status in ("draft", "sent")
        and offer.archived_at is None
        and offer.answer is None
        and len(included) > 0
    )


def get_shared_offer(conn: sqlite3.Connection, token: str) -> SharedOffer | None:
    """The client view of the offer with this share token, in any organization; None for an
    unknown or empty token. Archived offers stay shared: the client may still hold the link."""
    if not token:
        return None
    row = conn.execute(
        "SELECT o.*, g.name AS org_name FROM offers o JOIN organizations g ON g.id = o.org_id"
        " WHERE o.share_token = ?",
        (token,),
    ).fetchone()
    if row is None:
        return None
    offer = _offer(row)
    return shared_offer(
        offer.model_copy(update={"roles": line_roles(offer, conn)}),
        row["org_name"],
        _unavailable_slots(conn, row["org_id"], offer),
    )


# What #144 says a deal can no longer get: out of the Vault, bought by another deal, or not held.
_LOST_SLOT_STATES = ("gone", "sold_elsewhere", "not_held")


def _unavailable_slots(conn: sqlite3.Connection, org_id: int, offer: Offer) -> set[int]:
    """The offer's Tier 2 slots the client can no longer be sold. Empty once answered: the
    answered view lists what the deal was built with."""
    if offer.answer is not None or not offer.tier2.slots:
        return set()
    states = holds.offer_slot_states(conn, org_id, offer.id, [s.id for s in offer.tier2.slots])
    return {slot_id for slot_id, state in states.items() if state in _LOST_SLOT_STATES}


def _quoted(note: str | None) -> str:
    return f": “{note}”" if note else ""


def answer_offer(
    conn: sqlite3.Connection, token: str, body: ClientAnswerRequest, now: datetime
) -> SharedOffer | None:
    """Saves the client's answer on the link with this token (#131) and returns the client view;
    None for an unknown or empty token. Raises `AnswerError` when the link is closed and
    `AnswerTierError` for a Tier 2 accept without Tier 2 extras; nothing is saved then.

    An accept ("tier1" unless sent) sets the deal Won with the accepted total and writes a
    "status" event and a "client" event ("Accepted by Maria · Creators only · €9,457.50"); with
    "Creators only" the deal's Vault slots are released, not sold. "Changes" writes the client
    event ("Changes asked by Maria") and keeps the status. Both store the answer, which closes
    the link. The write lock is taken before the row is read, so a second answer sent at the
    same time reads the first one and gets `AnswerError`."""
    if not token:
        return None
    try:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT o.*, g.name AS org_name FROM offers o JOIN organizations g ON g.id = o.org_id"
            " WHERE o.share_token = ?",
            (token,),
        ).fetchone()
        if row is None:
            conn.rollback()
            return None
        offer = _offer(row)
        shared = shared_offer(
            offer, row["org_name"], _unavailable_slots(conn, row["org_id"], offer)
        )
        if not shared.can_answer:
            if offer.answer is not None:
                raise AnswerError("This offer was already answered")
            if not shared.creators:
                raise AnswerError("This offer has no creator to accept")
            raise AnswerError("This offer can no longer be answered")
        note = body.note or None
        if body.kind == "accepted":
            tier: AcceptTier = body.tier or "tier1"
            if tier == "tier2" and not has_tier2(offer):
                raise AnswerTierError("This offer has no Tier 2 extras to accept")
            total = shared.tier2_total_eur if tier == "tier2" else shared.tier1_total_eur
            if body.shown_total_cents != round(total * 100):
                raise AnswerChangedError(CHANGED_SINCE_OPENED)
            declined = [s.id for s in offer.tier2.slots] if tier == "tier1" else []
            answer = ClientAnswer(
                kind="accepted",
                name=body.name,
                note=note,
                tier=tier,
                total_eur=total,
                at=now,
                declined_slot_ids=declined,
            )
            conn.execute(
                "UPDATE offers SET status = 'won', answer_json = ? WHERE id = ?",
                (answer.model_dump_json(), offer.id),
            )
            if offer.status != "won":
                _add_event(conn, offer.id, now, "status", "Status set to Won")
            detail = f"Accepted by {body.name} · {_TIER_NAMES[tier]} · {_eur(total)}"
            _add_event(conn, offer.id, now, "client", detail + _quoted(note))
            # Creators only: the deal's Vault slots stay declined (they are in the saved answer,
            # which holds reads), so they are not sold, also after an archive and a restore.
            holds.sync_slot_statuses(conn, row["org_id"])
        else:
            answer = ClientAnswer(
                kind="changes", name=body.name, note=note, tier=None, total_eur=None, at=now
            )
            conn.execute(
                "UPDATE offers SET answer_json = ? WHERE id = ?",
                (answer.model_dump_json(), offer.id),
            )
            _add_event(
                conn, offer.id, now, "client", f"Changes asked by {body.name}{_quoted(note)}"
            )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return get_shared_offer(conn, token)


def describe_terms(before: DealTerms, after: DealTerms) -> list[str]:
    """One "terms" event detail per changed term, in `term_lines` order: "Exclusivity set to
    3 months" / "Exclusivity cleared", "Usage rights set" / "… cleared", "Peak season set" /
    "… cleared"."""
    details: list[str] = []
    if before.exclusivity != after.exclusivity:
        if after.exclusivity == "none":
            details.append("Exclusivity cleared")
        else:
            details.append(f"Exclusivity set to {_EXCLUSIVITY_NAMES[after.exclusivity]}")
    if before.usage_rights != after.usage_rights:
        details.append("Usage rights set" if after.usage_rights else "Usage rights cleared")
    if before.peak_season != after.peak_season:
        details.append("Peak season set" if after.peak_season else "Peak season cleared")
    return details


def _add_event(
    conn: sqlite3.Connection, offer_id: int, now: datetime, kind: OfferEventKind, detail: str
) -> None:
    conn.execute(
        "INSERT INTO offer_events (offer_id, at, kind, detail) VALUES (?, ?, ?, ?)",
        (offer_id, now.isoformat(), kind, detail),
    )


def _set_archived(
    conn: sqlite3.Connection, org_id: int, offer: Offer, archived: bool, now: datetime
) -> list[int]:
    """Archives or restores every offer of the organization with the offer's brief. Returns
    the ids that changed."""
    key = brief_key(offer)
    state = "IS NULL" if archived else "IS NOT NULL"
    rows = conn.execute(
        f"SELECT * FROM offers WHERE org_id = ? AND archived_at {state}", (org_id,)
    ).fetchall()
    ids = [r["id"] for r in rows if brief_key(_offer(r)) == key]
    value = now.isoformat() if archived else None
    conn.executemany(
        "UPDATE offers SET archived_at = ? WHERE id = ?", [(value, offer_id) for offer_id in ids]
    )
    return ids


def update_offer(
    conn: sqlite3.Connection, org_id: int, offer_id: int, patch: OfferPatch, now: datetime
) -> Offer | None:
    """Applies the patch in one transaction and returns the offer, or None outside the
    organization. Raises `EditError` (nothing saved) for edits the offer cannot take, for
    new edits or terms on a Won deal that the patch does not move out of Won (#131), and for a
    landing page that is not an http or https link. The landing page is allowed on a Won deal.

    The client's answer (#131): new edits or terms clear a "changes" answer (the link opens
    again); a status leaving Won clears an accept and the slots it declined. A landing page
    that is not an http or https link is an `EditError`; a Won deal takes it.
    The write lock is taken before the offer is read."""
    # The write lock comes first: the Won lock below reads the status inside it, so a client's
    # accept racing this save cannot be overwritten with edits (#131).
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        offer = get_offer(conn, org_id, offer_id)
        if offer is None:
            conn.rollback()
            return None
        edits = normalize_edits(offer, patch.edits) if patch.edits is not None else None
        terms = patch.terms if patch.terms is not None and patch.terms != offer.terms else None
        new_edits = edits is not None and edits != offer.edits
        stays_won = offer.status == "won" and patch.status in (None, "won")
        if stays_won and (new_edits or terms is not None):
            raise EditError(WON_LOCKED)
        leaves_won = offer.status == "won" and patch.status is not None and patch.status != "won"
        # The landing page (#131): "" clears it; a Won deal takes it (the Results section sets it).
        landing: str | None = None
        if patch.landing_url is not None:
            landing = patch.landing_url
            if landing and not tracking.valid_landing(landing):
                raise EditError(BAD_LANDING)
        # The edited event's total is the one saved: with the new terms when they change too.
        termed = (
            offer.model_copy(update={"terms": terms, "term_factors": _kept_factors(offer, terms)})
            if terms is not None
            else offer
        )
        changed = False
        answer = offer.answer
        if answer is not None and (
            (answer.kind == "changes" and (new_edits or terms is not None))
            or (answer.kind == "accepted" and leaves_won)
        ):
            conn.execute("UPDATE offers SET answer_json = NULL WHERE id = ?", (offer_id,))
        if new_edits:
            assert edits is not None
            edited = termed.model_copy(update={"edits": edits})
            conn.execute(
                "UPDATE offers SET edits_json = ?, total_eur = ? WHERE id = ?",
                (
                    _EDITS.dump_json(edits, exclude_none=True).decode(),
                    current_total(edited),
                    offer_id,
                ),
            )
            _add_event(conn, offer_id, now, "edited", describe_edits(termed, offer.edits, edits))
            changed = True
        if terms is not None:
            saved_edits = edits if edits is not None else offer.edits
            priced = termed.model_copy(update={"edits": saved_edits})
            conn.execute(
                "UPDATE offers SET terms_json = ?, total_eur = ? WHERE id = ?",
                (_terms_json(terms, termed.term_factors), current_total(priced), offer_id),
            )
            for detail in describe_terms(offer.terms, terms):
                _add_event(conn, offer_id, now, "terms", detail)
            changed = True
        if patch.landing_url is not None and (landing or None) != offer.landing_url:
            # No event and no new `updated_at`: the landing page changes no price, and the
            # contract's "saved on" stays the rep's last save of the offer.
            conn.execute(
                "UPDATE offers SET landing_url = ? WHERE id = ?", (landing or None, offer_id)
            )
        if patch.status is not None and patch.status != offer.status:
            conn.execute("UPDATE offers SET status = ? WHERE id = ?", (patch.status, offer_id))
            _add_event(
                conn, offer_id, now, "status", f"Status set to {_STATUS_NAMES[patch.status]}"
            )
            changed = True
        if patch.archived is not None and (offer.archived_at is not None) != patch.archived:
            moved = _set_archived(conn, org_id, offer, patch.archived, now)
            kind: OfferEventKind = "archived" if patch.archived else "restored"
            if patch.archived:
                moved = [offer_id] if moved else []
            # Every restored sibling gets the event too: the Vault's guard for a restored Won
            # deal reads it from the deal's own timeline.
            for moved_id in moved:
                _add_event(conn, moved_id, now, kind, "Archived" if patch.archived else "Restored")
            changed = changed or bool(moved)
        if changed:
            conn.execute(
                "UPDATE offers SET updated_at = ? WHERE id = ?", (now.isoformat(), offer_id)
            )
            # A status or archive change moves the Vault slots this deal lists (#136).
            holds.sync_slot_statuses(conn, org_id)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return get_offer(conn, org_id, offer_id)
