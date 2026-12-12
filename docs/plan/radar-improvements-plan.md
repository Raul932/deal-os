# Market Radar after #114: improvement plan

For a new Claude Code session starting from `main`. Read `docs/plan/radar-improvements.md`
first: it records what the real run showed and why. This file turns it into issues.

## How to use this plan

1. For each issue below, in order: create the GitHub issue (template
   `.github/ISSUE_TEMPLATE/task.md`) and copy its acceptance criteria. Get Emanuel's OK on
   them before planning (CLAUDE.md → Issues and planning).
2. Plan each issue in plan mode: `superpowers:brainstorming`, then `superpowers:writing-plans`
   (spec + plan files under `docs/superpowers/`).
3. Emanuel builds end to end (backend + frontend), branch `fe/<issue#>-slug` from fresh
   `main`. Only the named test files run locally; CI runs the rest. Run `/impeccable audit`
   after UI changes. Open the PR and stop; Raul's pipeline reviews and merges.
4. Real data: watchlist creators are org 1 (Global Records Group). Chrome exports live under
   `data/imports/chrome/` (prompts in `docs/plan/radar-chrome-prompts.md`). Pipeline:
   `uv run python -m scripts.ingest <names> --org global-records-group`, then
   `scripts.detect`, then `scripts.cluster_campaigns --org global-records-group --save`.
   Until the PR is merged, run these with `DATA_DIR` pointing at a scratch copy of `data/`,
   never the shared `data/deal_os.db`.
   Share data with `pnpm data:push` only after Emanuel says so.

Order: R1 → R2 → R3 are the core; R4–R9 build on them. R10 is housekeeping.

---

## R1. Real numbers: views, spend and score

**Why:** Instagram exports have no views, so spend is unknown (`None`, shown as unknown since #148, not €0) and the score is 0%
(only the score treats unknown views as 0; scores are
relative to the single most-viewed campaign).

- Chrome: run the follower backfill (`data/imports/chrome/profiles/instagram.json`); the Instagram session
  writes reel plays; the TikTok session writes `playCount`.
- New score in `app/graphs/radar.py` with weights in `config/pricing.yaml`: paid posts,
  distinct creators, recency, views (when known), budget tier, contact found. Each part is
  stored on the opportunity (`score_parts`) and shown on the card ("why 72%").
- Spend: when views are unknown and followers too, a floor per budget tier from
  `pricing.yaml`, marked as an estimate (it replaces `None` with a labelled figure).
  Open decision for Raul: does R1 show a budget-tier floor as a rival's spend (#148 made it
  `None` on purpose; #154 proposed the floor only for Build)? Option A: keep spend `None`
  and apply the floor only in `counter_budget`/Build (R2). Option B: show the floor, and
  `frontend/lib/pricing.ts` and its test change together with `pricing.py`.

Acceptance criteria:
- [ ] Every Instagram campaign of a creator in `data/imports/chrome/profiles/instagram.json`
  shows "~N views (estimate)". Spend: if Raul chooses option B, a spend > €0 labelled as an
  estimate, and `pricing.ts` and its test change with `pricing.py`; if option A, spend stays
  `None`, shown as unknown.
- [ ] No opportunity on real data has score 0 unless it has no paid post in the window.
- [ ] Each opportunity card shows its score parts; `pytest` covers each part and the
  weights come from `pricing.yaml`.
- [ ] `pricing.py` holds every euro figure (no LLM arithmetic).
- [ ] `schemas.py` (`score_parts`), a `contracts/mocks/` fixture and `pnpm types` are done in
  the same PR; the other developer is told about the shared-file change and mock change;
  the opportunity endpoints stay org-scoped.

## R2. "Pitch this brand" and counter-campaign that fit

Three issues, each with its own criteria: R2a (target and budget), R2b (match and why),
R2c (progress text).

**Why:** Build gets an empty target audience (weighted by 0 views; watchlist creators have
no audience data), the €5,000 floor budget, and picks Tier 1 by price.

**R2a. Target and budget**

- Target audience: weight by estimated views from R1; fallback to the category's default
  audience (new `config/category_audience.yaml`).
- Budget: from R1 spend; floor per budget tier.

Acceptance criteria (R2a):
- [ ] On real data, the Borotalco "Pitch this brand" build has a non-empty target audience
  and a budget from the estimated spend (not the €5,000 floor unless spend ≤ €5,000).
- [ ] Build still finishes in under 60 s on real data.

**R2b. Match and why**

- Match: use the campaign angle and key messages (voice/tone fit from
  `services/voice.py` / `match_score.py`) as a factor; brand factor for new catalog brands.
- Show "why this creator" (top 2 reasons) on each Tier 1 pick.

Acceptance criteria (R2b):
- [ ] Two campaigns with different angles produce different Tier 1 orders (test).
- [ ] Every Tier 1 card shows at least one "why" reason.

**R2c. Progress text**

- Fix the progress text: "35 creators in Tier 1" must count included creators only.

Acceptance criteria (R2c):
- [ ] The assemble step text matches the number of included creators.

## R3. One-click outreach

Three issues, each with its own criteria: R3a (channel), R3b (one-click pitch and
`contacted_at`), R3c (Chrome contacts prompt).

**Why:** most real contacts are contact forms or phone numbers shown as bare URLs; the pitch
email exists but is not one click from the card.

**R3a. Channel**

- `brand_contacts.channel`: email / form / phone / agency (import infers it; the Chrome
  contacts prompt writes it). Rank: verified, then email > agency > form > phone.
  Open decision for Raul: does `channel=agency` overlap the existing `kind=agency`? Option A:
  `channel` is the medium only (email, form, phone) and the agency stays in `kind`. Option B:
  keep `agency` as a channel value.

Acceptance criteria (R3a):
- [ ] Every contact on real data has a channel; form contacts show "Contact form", not a URL.
- [ ] `schemas.py`, a `contracts/mocks/` fixture and `pnpm types` are done in the same PR; the
  other developer is told about the shared-file and mock change.
- [ ] Depends on Raul's decision above: the agency is counted from `channel` (B) or `kind` (A),
  not both.
- [ ] Depends on Raul's decision: either "at least 8 brands on real data have an email or
  agency contact" is accepted as a target (Open decision for Raul: is it achievable under the
  no-guess and no-LinkedIn rules, since big brands often publish only contact forms?), or it is
  replaced by a process check (each listed source is tried and recorded). No guessed contacts.

**R3b. One-click pitch and `contacted_at`**

- Card: "Write pitch" opens the pitch preview (`POST /api/pitches`) for that opportunity,
  with evidence bullets and the named-person notice; buttons "Copy email" and "Copy for
  contact form" (plain text, no links), "Open form".
- Log `contacted_at` + channel when a rep copies or opens; the card shows "Contacted 2 days
  ago". Sending stays manual.

Acceptance criteria (R3b):
- [ ] From an opportunity card, a pitch preview opens in one click, with no digit that is
  not in the facts (AC-10 test still passes).
- [ ] Copy or open logs `contacted_at`; it survives a reload and is org-scoped.
- [ ] `schemas.py` (`contacted_at`), a `contracts/mocks/` fixture and `pnpm types` are done in
  the same PR; the other developer is told about the shared-file and mock change.

**R3c. Chrome contacts prompt**

- Chrome contacts prompt: also check the Instagram business "Email" button, press pages,
  the agency credited in posts, and the parent company's PR contact. Never LinkedIn, never
  guessed.

Acceptance criteria (R3c):
- [ ] `docs/plan/radar-chrome-prompts.md` lists the extra sources and says never LinkedIn,
  never guessed.

## R4. Unconfirmed leads a rep can act on

- "Confirm" moves a lead into the ledger as `paid_ad` with detector `rep` and the rep's note;
  it then clusters into a campaign at the next scan. "Dismiss" hides it.
  Open decision for Raul: #114 decided that unlabelled ads are Soft Warnings and never
  campaigns, Build or pitches. Does Confirm turn an unlabelled lead into a campaign? Option A:
  no, Confirm only applies to leads with a label. Option B: a separate `rep_confirmed` state.
  Option C: an explicit exception to #114.
- Group a creator's story series (same brand, same day) into one evidence row.
- Map lead handles to catalog brands via the contacts file `handles`.

Acceptance criteria:
- [ ] Confirming a real lead has the outcome Raul decides above (campaign, `rep_confirmed`
  state, or no campaign for unlabelled leads) after the next scan; dismissing hides it after
  reload.
- [ ] Confirm and dismiss are org-scoped and survive a reload.
- [ ] `schemas.py`, a `contracts/mocks/` fixture and `pnpm types` are done in the same PR; the
  other developer is told about the shared-file and mock change.
- [ ] Alina Ceușan's @tasihomestudio stories show as one series row.

## R5. Brand and competitor catalog from the Chrome files

- Import `data/imports/chrome/contacts/competitors_suggested.json` as catalog suggestions a rep approves in
  the Sponsors screen (brand, category, competitors, handles as name variants).
- Campaign brands not in the catalog get a suggestion automatically (existing sponsor
  suggestion LLM, Pydantic-validated, cached).

Acceptance criteria:
- [ ] Approving a suggestion adds the brand with competitors; the next scan shows its
  competitor cards.
- [ ] No campaign on real data shows a raw handle as its brand after approval.
- [ ] Suggestions go through `call_llm(check=...)`, are cached per brand under `data/cache/`,
  replay under DEMO_MODE (no live calls), and are made at most once per brand, within the
  Gemini free-tier quota of 20 requests a day per model.

## R6. TikTok in the ledger

- The TikTok session exports posts of creators it finds (e.g. melekminca) to
  `data/imports/apify/tiktok/<handle>.json`, not only discovery rows; stories to
  `data/imports/chrome/stories/tiktok/`.
- Discovery rows for creators already on the watchlist trigger nothing new; others become
  watchlist candidates (existing flow).

Acceptance criteria:
- [ ] At least 1 real TikTok paid item from a watchlist creator is in `brand_exposures`
  and in a campaign (closes the last open #114 criterion).

## R7. Story capture time

- Keep `capturedAt` on `content_items` and the exposure; the evidence viewer says
  "Story posted <date>, saved <date>".

Acceptance criteria:
- [ ] A real story's evidence shows both dates; `pytest` covers the import.
- [ ] `schemas.py` (`captured_at`), a `contracts/mocks/` fixture and `pnpm types` are done in
  the same PR; the other developer is told about the shared-file and mock change.

## R8. "Ads this week" wall (the wow screen)

- A Radar tab with one timeline of every outside creator's paid posts and stories of the
  last 7 days: screenshot, creator, brand, label. Filter by platform and category. Tap →
  campaign → "Pitch this brand".
- Counts at the top: ads this week, brands, creators, brands with a contact.

Acceptance criteria:
- [ ] On real data the wall shows every paid exposure of the last 7 days with its
  screenshot, newest first, and nothing from `contracts/mocks/`.
- [ ] The wall endpoint is org-scoped: only the active org's exposures appear.
- [ ] Tapping an item opens its campaign card; keyboard and 44 px targets pass the
  `/impeccable audit`.

## R9. Feed order and noise

- Rank campaign cards by the R1 score, then recency; collapse campaigns older than 30 days
  under "Earlier".
- Mark brands we already work with (catalog partner) and roster creators in mixed clusters.

Acceptance criteria:
- [ ] The first card on real data is the highest-score campaign; older ones are collapsed.

## R10. Housekeeping

Two issues, each with its own criteria: R10a (`data:push`), R10b (audit minors).

**R10a. `data:push`**

- `pnpm data:push`: an option to push only `deal_os.db` + `media/frames` (today 310 MB).

Acceptance criteria (R10a):
- [ ] `pnpm data:push --small` uploads under 150 MB.

**R10b. Audit minors**

- The audit minors from #114: "Copied" state announced and reset; no crossed-swords icon on
  "Pitch this brand"; "opens in a new tab" on external links; one shared pill style.

Acceptance criteria (R10b):
- [ ] `/impeccable audit` on the Radar screen has no P2 finding.
