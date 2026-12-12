# Creator pricing rules (#117): design

Plan: `docs/superpowers/plans/2026-12-12-117-creator-pricing-rules.md`. Mockups: https://claude.ai/artifact/LKuF33edWVEnvTaMr6QaQm

## Design

### Decided by Raul (2026-12-12)

- The editor is a section on the creator's **profile page** (the card click keeps opening
  the profile). The same editor is reachable from **Setup's creator row**.
- Editable per creator: name, agency, roster or watchlist, fixed base fee or views × CPM,
  the CPM, and per category: default, own multiplier or never. **Handles stay read-only.**
- Editable per **organization**: the default multiplier per category, the default for all
  other categories, and the ecosystem-partner discount.
- The rules apply to **every creator**, base fee or CPM.
- The **offer card shows the build-up** of the price. Its slider is not changed, including
  the effective-CPM label a base-fee creator's slider already shows.
- The Pricing section lists only the categories that have a rule, plus "Add a category":
  25 rows are too many for a demo.
- One new issue for all of it; Raul's agents also build the Setup creator row and the
  offer-card build-up that #90 gave to Marcu.

### The price, for every creator

```
base     = base_fee_eur                          fixed base fee on
         = median_views_10 / 1000 × cpm_eur      otherwise (own CPM, else the tier's CPM)
category = the creator's own multiplier for the brief's category, if set
           else the organization's default for that category
           else the organization's default for all other categories (also with no category)
partner  = the organization's partner discount if the brand is an ecosystem partner, else 1
price    = base × category × partner, exact decimals, rounded to cents half-up once
```

- A creator's own multiplier **replaces** the default: INNA × betting = 25,000 × 5 = €125,000.
- "Never" for a category: the creator is left out of an offer in that category, listed
  under excluded with "INNA does not work with betting brands" and the price they would
  have cost. Works for any creator.
- A category is default, own multiplier or never: never both of the last two.
- Rules are per category, not per brand.
- An organization that never edited its defaults uses the values of `pricing.yaml`.
- Edits change the next offer run. Saved offers keep their prices.
- At ×1 and no partner, a CPM creator's price and CPM are what they are today.
- The Radar's spend estimate uses the same function, so a creator has one price.

### What the screens do

**Creator profile, new "Pricing" section under the header**

```
Pricing
Price starts from [ Fixed base fee | Views × CPM ]   Base fee [ 25000 ]        €25,000.00

Category            Rule                              Multiplier    INNA's price
Betting             ( Default | Own | Never )         × [5]         €125,000.00
Beer                ( Default | Own | Never )         × 1.4          €35,000.00
Energy drinks       ( Default | Own | Never )         × 1.15         €28,750.00
Another category  [ Add a category v ]

                                   1 unsaved change   [ Discard ]  [ Save changes ]
```

- The table lists only the categories that have a rule: the organization's own defaults
  plus this creator's own multipliers and nevers. "Add a category" brings any of the other
  shared categories in. The shared category list itself is not shortened: sponsors and the
  Vault match on it.
- Prices in the table come from the backend, also while typing (a preview request with
  the unsaved values).
- With "Views × CPM": a CPM field; empty means the tier's CPM, shown as the placeholder.
  Switching off the fixed fee keeps the stored fee.
- One Save, with a count of unsaved changes. A refused value shows the backend's message.
- "Edit details" in the header opens a dialog: name, agency (the organization's own
  brands), roster or watchlist. Handles are explained as read-only.

**Setup**

- Creator row: a one-line pricing summary ("Base fee €25,000 · Betting × 5") and an Edit
  button that opens the same editor in a side sheet.
- New "Pricing rules" section: one row per category that has its own default (betting,
  beer, energy drinks today), "Add a category", "All other categories", and the
  ecosystem-partner discount. One Save.

**Offer card**, under the price:

```
€125,000.00
€25,000.00           base fee
× 5 betting          INNA's own rule
```
or `55.8K views × €10.00 CPM` / `× 1.8 betting  organization default`, plus
`× 0.9 ecosystem partner  partner discount` when it applies. An offer saved before this
change shows the price alone. While a card's slider is moved off the offer's CPM, the
build-up is replaced by "Price edited with the slider".

### Approaches

1. **Picked: rules on the creator, defaults on the organization, one price function.**
2. Slider moves the base with the multipliers on top (#90 as written): rejected, it changes
   the mirrored price maths in `pricing.py` and `pricing.ts`, and Raul chose the build-up
   without it.
3. A euro price per creator per category: rejected, the founder's model is a fee and
   multipliers (#89's spec rejected it too).

### Not in this work

Per-brand multipliers (#89's sponsor `price_factor`); a brief that cannot run without a
category (#89, revised); the offer slider moving the base fee (#90); editing handles;
deleting a creator.

