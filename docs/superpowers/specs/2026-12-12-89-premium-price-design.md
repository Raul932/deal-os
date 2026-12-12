# Spec: Premium price (issue #89)

**Intent.** A premium creator's price moves with the brand asking for them. Premium is a flag
the agency sets per creator. Everyone else keeps the CPM price, unchanged.

**Formula.** `price = base_fee_eur × category_factor(brand category) × partner_factor`,
computed in exact decimals and rounded to cents half-up in `backend/app/services/pricing.py`.
- `category_factor`: `brand_factor.by_category[category]` from `config/pricing.yaml`, else
  `brand_factor.default` (1.0). Also 1.0 when the brief has no category.
- `partner_factor`: `brand_factor.ecosystem_partner` (0.9) when the brief's brand is in the
  org's sponsor catalog with `is_ecosystem_partner`, else 1.0. Found with `find_sponsor`, so any
  spelling or name variant matches.
- Values are placeholders until the founder gives real ones: betting 1.8, beer 1.4,
  energy_drinks 1.15, default 1.0, ecosystem_partner 0.9.

**The brand's category** is the one the offer uses: `brief.category`, else the expansion's
category.

**Refused categories.** A premium creator can list categories they refuse (names from
`config/categories.yaml`). They only count while the creator is premium. A premium creator
whose list holds the brief's category is not ranked. They show in the offer's `excluded` as a
hard block, with the reason `"<name> does not work with <category> brands (premium refusal)"`
and the price they would have cost. They are in no tier total. A creator the brief's ledger
exclusions already rule out shows once, as that exclusion.

**Offer shape.** `OfferCreator` gains `pricing_mode: "cpm" | "premium"` (default `"cpm"`) and
`premium: PremiumPrice | None` (base fee, category, category factor, partner factor). For a
premium creator, `cpm_eur` is the effective CPM (price ÷ median views × 1000, in cents), so the
card's CPM stays true. Saved offers without the new fields still load.

**Setting it.** New `PATCH /api/creators/{id}` with `is_premium`, `base_fee_eur`,
`refused_categories`, all optional (`null` leaves the stored value). It returns 422 for
`is_premium: true` with no stored or sent base fee above 0, a base fee of 0 or less, or a
refused category not in `categories.yaml`, and 404 for a creator outside the org. Turning
premium off keeps the stored fee and refusals. `CreatorSummary` returns the three fields.

**Approaches considered.** (1) A premium branch in the inbound graph's three pricers through
one shared helper, with the factors in `pricing.py`: picked. (2) Folding the brand into
`creator_price` itself: rejected, because `creator_price` is mirrored in
`frontend/lib/pricing.ts` and #90 must not change that file. (3) A per-creator price table by
brand: rejected, because the founder's model is one fee and category factors.

**Non-goals.** The Radar's rival-spend estimate (`graphs/radar.py::creator_spend`) stays on
CPM. The creators CSV import does not carry the premium fields. There is no frontend work: #90
does that.

**Anti-goals.** No LLM writes a price. A non-premium creator's price must not change.
