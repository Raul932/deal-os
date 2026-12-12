# Market Radar brand outreach (#114) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One outside creator's paid post or story becomes a Radar campaign with a "Pitch this brand" opportunity, a saved story screenshot as evidence, and an unverified brand contact.

**Architecture:** Extend the existing Radar. Contract first (schemas, mocks, `pnpm types`), then the campaign rule, story import, brand contacts, `same_brand` opportunities and Build, the pitch branch, and last the Radar UI. Stories and contacts arrive as Claude-in-Chrome export files under `data/imports/chrome/`; the backend only reads files.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLite, LangGraph, pytest (backend, `uv run` from `backend/`); Next.js 16, TypeScript, Tailwind 4, shadcn/ui, Vitest (frontend, `pnpm --dir frontend`).

**Spec:** `docs/superpowers/specs/2026-12-12-114-radar-brand-outreach-design.md` (issue #114 holds the acceptance criteria).

## Global Constraints

- No full test runs locally: never `pnpm check`, `pnpm check:be`, `pnpm check:fe`, bare `uv run pytest`, bare `pnpm --dir frontend test` or `next build`. Run only the test files named in each task, plus `uv run ruff check <files>`, `uv run ruff format --check <files>`, `uv run pyright <files>` (backend) or `pnpm --dir frontend exec eslint <files>` and `pnpm --dir frontend typecheck` (frontend).
- `pnpm types` runs (repo root) after every change to a response model; commit `contracts/openapi.json` and `frontend/lib/types.ts` with it.
- Every euro figure from `backend/app/services/pricing.py`. Every LLM call Pydantic-validated and cached.
- No contact from `linkedin.com`; no guessed addresses; re-import never changes `status`.
- No story in the ledger without its screenshot file.
- A campaign needs ≥1 creator with `is_roster = 0`; `campaign_min_creators: 1`.
- Named-person notice, exact text: `I found your address on {source_url}. Reply 'stop' and I won't write again.`
- Commit after every task; messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never push to `main`, never force-push, never `--no-verify`.
- UI work follows `frontend/AGENTS.md` and the project design rules; run `/impeccable audit` on the Radar screen after Task 8.

## Review Focus

1. A brand whose contacts are all `opted_out` or `bounced` → opportunity has `contact: null`, card says "No contact found yet" (Task 4 test `test_opted_out_and_bounced_are_never_best`).
2. A story export that names a screenshot that is missing → skipped with a warning, nothing written (Task 3 test `test_story_without_screenshot_is_skipped`).
3. A brand outside the catalog tagged by handle (`lidlromania`) while the contact file says "Lidl" → contact still matched via `handles` (Task 4 test `test_contact_matches_by_handle`).
4. A re-scan after a contact was opted out, and a re-import of the same contact → still opted out (Task 4 test `test_reimport_keeps_status`).
5. A cluster that mixes one roster creator and one outsider → still a campaign, and Build for `same_brand` does not block the roster creator for promoting that brand (Task 2 `test_mixed_cluster_is_a_campaign`, Task 5 `test_same_brand_build_blocks_no_campaign_creator`).

---

### Task 1: Contract — schemas, mocks, types

**Files:**
- Modify: `backend/app/models/schemas.py`
- Modify: `contracts/mocks/campaigns.json`, and the opportunities mock in `contracts/mocks/` (create `contracts/mocks/opportunities.json` if none exists)
- Generated: `contracts/openapi.json`, `frontend/lib/types.ts`
- Test: `backend/tests/test_schemas.py`

**Interfaces:**
- Produces:
  - `ContactKind = Literal["generic", "person", "agency"]`
  - `ContactStatus = Literal["unverified", "verified", "bounced", "opted_out"]`
  - `class BrandContact(BaseModel): id: int; brand: str; handles: list[str]; value: str; kind: ContactKind; source_url: str; found_at: date; status: ContactStatus`
  - `class ContactStatusUpdate(BaseModel): status: ContactStatus`
  - `OpportunityKind = Literal["same_brand", "competitor"]`
  - `Opportunity.kind: OpportunityKind = "competitor"`, `Opportunity.contact: BrandContact | None = None`
  - `Exposure.is_story: bool = False`

- [ ] **Step 1: Write the failing tests** in `test_schemas.py`:
  `test_opportunity_defaults_to_competitor_without_contact` (an `Opportunity` built without `kind`/`contact` has `kind == "competitor"`, `contact is None`); `test_brand_contact_rejects_unknown_status` (`status="maybe"` raises `ValidationError`); `test_exposure_is_story_defaults_false`.
- [ ] **Step 2: Run** `uv run pytest tests/test_schemas.py -q` → FAIL (names not defined).
- [ ] **Step 3: Add the types above** to `schemas.py`, next to `Opportunity` and `Exposure`.
- [ ] **Step 4: Run** the test file → PASS.
- [ ] **Step 5: Mocks.** Add to `contracts/mocks/`: one story exposure (`is_story: true`, `platform: "instagram"`, `evidence_frame_url` set) in a campaign with one outside creator; one `same_brand` opportunity with an `unverified` generic contact; one `competitor` opportunity with `contact: null`.
- [ ] **Step 6: Run** `pnpm types` from the repo root → `contracts/openapi.json` and `frontend/lib/types.ts` change; `pnpm --dir frontend typecheck` passes.
- [ ] **Step 7: Commit** `Contract for #114: story exposures, opportunity kind, brand contacts`.

### Task 2: Campaign rule — one outside creator is enough

**Files:**
- Modify: `backend/app/graphs/radar.py` (`PaidPost`, `load_paid_posts`, `cluster_campaigns`, `_why_now`)
- Modify: `backend/config/pricing.yaml` (`campaign_min_creators: 1`)
- Test: `backend/tests/test_radar.py`

**Interfaces:**
- Produces: `PaidPost.is_roster: bool = False` (last field, default keeps existing constructors valid). `cluster_campaigns` keeps its signature.

- [ ] **Step 1: Tests.** Replace `test_single_creator_is_not_a_campaign` with:
  - `test_single_outside_creator_is_a_campaign`: `cluster_campaigns([post(1, -2)], TODAY, CFG_ONE)` has 1 cluster, where `CFG_ONE = CFG.model_copy(update={"campaign_min_creators": 1})`.
  - `test_roster_only_cluster_is_dropped`: two posts by roster creators (`is_roster=True`) for one brand → `[]`.
  - `test_mixed_cluster_is_a_campaign`: one roster post + one outside post, same brand, 3 days apart → 1 cluster with both creator ids.
  - `test_config_minimum_is_one`: `load_pricing().campaign_min_creators == 1`.
  - `test_load_paid_posts_carries_is_roster` (uses the `conn`/`org` fixtures and existing `creator`/`paid` helpers): a watchlist creator's paid row loads with `is_roster is False`, a roster one with `True`.
  - `test_why_now_says_one_creator`: for a 1-creator draft the text contains `"with 1 creator "` and not `"1 creators"`.
  Give the `post()` helper an `is_roster: bool = False` parameter.
- [ ] **Step 2: Run** `uv run pytest tests/test_radar.py -q` → the new tests FAIL.
- [ ] **Step 3: Implement.** `load_paid_posts` selects `c.is_roster`; `cluster_campaigns` keeps a cluster when `len(c.creator_ids) >= cfg.campaign_min_creators and any(not p.is_roster for p in c.posts)` (use the cluster's post tuple field as named in `Cluster`); update its docstring; `_why_now` pluralizes "creator"; set `pricing.yaml` to 1.
- [ ] **Step 4: Run** `uv run pytest tests/test_radar.py tests/test_radar_graph.py tests/test_radar_store.py tests/test_cluster_campaigns_cli.py -q` → PASS. Fix any existing test that relied on the minimum of 2 by giving it an explicit `campaign_min_creators: 2` config or outside creators, never by weakening the new rule.
- [ ] **Step 5: Commit** `Radar: one outside creator makes a campaign, roster-only deals stay out (#114)`.

### Task 3: Stories — import, column, ledger, exposure

**Files:**
- Create: `backend/app/services/story_import.py`
- Modify: `backend/app/services/content.py` (`IngestedPost.is_story`, `UPSERT_SQL`)
- Modify: `backend/app/models/db.py` (`ADDED_COLUMNS` += `("content_items", "is_story", "INTEGER NOT NULL DEFAULT 0")`)
- Modify: `backend/app/services/ingest.py` (`ingest_creator` calls the story import)
- Modify: `backend/app/services/detection.py` (`detect_unknown_brand`)
- Modify: `backend/app/services/ledger.py` (passes `is_story`)
- Modify: `backend/app/services/creators.py` (`EXPOSURE_SELECT`/`exposure_from_row` fill `Exposure.is_story`)
- Create: `backend/tests/fixtures/stories/instagram/andra.json`, `backend/tests/fixtures/stories/tiktok/andra.json`
- Test: `backend/tests/test_story_import.py`, `backend/tests/test_ledger.py`

**Interfaces:**
- Produces:
  - `story_import.import_path(platform: Literal["instagram","tiktok"], handle: str) -> Path` → `data/imports/chrome/stories/<platform>/<handle>.json`
  - `story_import.screenshot_path(platform, story_id: str) -> Path` → `data/imports/chrome/<platform>/screens/story-<story_id>.png`
  - `story_import.latest_stories(platform, handle: str, warnings: list[str] | None = None) -> list[IngestedPost]`
  - `story_import.story_caption(item: dict[str, JsonValue]) -> str | None`
  - `IngestedPost.is_story: bool = False`
  - `detect_unknown_brand(text, is_sponsored, disclosures, platform, owner=None, *, is_story: bool = False)`
- Consumes: `instagram_import._clean`, `import_files.path_under/read_json/safe_name`, `media.evidence_image` (reads the screenshot by key `story-<id>`).

- [ ] **Step 1: Tests** in `test_story_import.py` (use `monkeypatch` on `data_dir` as `test_instagram_import.py` does):
  - `test_labelled_story_becomes_sponsored_item`: fixture item with `paidPartnershipLabel: true`, `partnerBrand: "lidlromania"`, a screenshot file present → one `IngestedPost` with `external_id == "story-<storyId>"`, `is_story is True`, `is_sponsored is True`, `views is None`, `posted_at == takenAt`.
  - `test_caption_starts_with_partner_tag`: `story_caption(item)` starts with `"@lidlromania\nPaid partnership with lidlromania"`, then `visibleText`, then `@<mention>` for each other mention.
  - `test_story_without_screenshot_is_skipped`: no screenshot → `[]`, one warning naming the story id.
  - `test_unsafe_story_id_is_skipped`: `storyId: "../x"` → `[]`.
  - `test_no_file_means_no_stories`: missing handle file → `[]`, no warning.
  In `test_ledger.py`:
  - `test_tiktok_story_for_unknown_brand_is_detected`: `detect_unknown_brand("@brandx\nPaid partnership with brandx", True, disclosures, "tiktok", is_story=True)` returns brand `"brandx"`; same call with `is_story=False` returns `None`.
  - `test_story_exposure_has_screenshot_and_flag`: ingest a stored story item with its screenshot, run Layer 1 → exposure row has `evidence_frame_path` ending in `instagram-story-<id>.png` (as `frame_rel_path` names it) and the API `Exposure.is_story is True`.
- [ ] **Step 2: Run** `uv run pytest tests/test_story_import.py tests/test_ledger.py -q` → FAIL.
- [ ] **Step 3: Implement** the column, `IngestedPost.is_story` (+ `UPSERT_SQL` column), `story_import.py`, the `detect_unknown_brand` gate (`platform == "instagram" or (platform == "tiktok" and is_story)`), the ledger call passing `bool(post["is_story"])`, and `Exposure.is_story` from `ci.is_story`. In `ingest_creator`, after the Instagram block, one `try` per platform: `upsert_content_items(conn, creator_id, story_import.latest_stories(platform, handle, report.warnings))` for each of `instagram_handle`/`tiktok_handle` that is set; failures go to `errors` like the other blocks. Stories are never pruned by the 50-post limit of posts (they have their own file).
- [ ] **Step 4: Run** the two test files plus `tests/test_ingest.py tests/test_instagram_import.py tests/test_db.py -q` → PASS.
- [ ] **Step 5: Commit** `Stories from the Chrome export enter the ledger with their screenshot (#114)`.

### Task 4: Brand contacts — table, import, best contact, PATCH

**Files:**
- Create: `backend/app/services/brand_contacts.py`
- Create: `backend/app/api/brand_contacts.py` (router registered where the other routers are)
- Create: `backend/scripts/import_contacts.py`
- Modify: `backend/app/models/db.py` (table)
- Modify: `backend/app/services/ingest.py` (imports contacts once per ingest run, for the run's org)
- Modify: `backend/app/services/radar.py` (`_opportunity_from_row` fills `contact`)
- Test: `backend/tests/test_brand_contacts.py`, `backend/tests/test_brand_contacts_api.py`

**Interfaces:**
- Table:
  ```sql
  CREATE TABLE IF NOT EXISTS brand_contacts (
      id INTEGER PRIMARY KEY,
      org_id INTEGER NOT NULL REFERENCES organizations(id),
      brand TEXT NOT NULL,
      handles_json TEXT NOT NULL DEFAULT '[]',
      value TEXT NOT NULL,
      kind TEXT NOT NULL,
      source_url TEXT NOT NULL,
      found_at TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'unverified',
      UNIQUE (org_id, brand, value)
  );
  ```
- Produces:
  - `CONTACTS_FILE = data_dir() / "imports" / "chrome" / "contacts" / "brands.json"`
  - `import_contacts(conn, org_id: int, items: list[JsonValue], warnings: list[str]) -> int` (rows written)
  - `import_contacts_file(conn, org_id: int, warnings: list[str]) -> int` (0 without a file)
  - `best_contact(conn, org_id: int, brand: str) -> BrandContact | None`
  - `set_status(conn, org_id: int, contact_id: int, status: ContactStatus) -> BrandContact | None`
  - `PATCH /api/brand-contacts/{contact_id}` body `ContactStatusUpdate`, response `BrandContact`, 404 for another org's or a missing id.
- Matching (`best_contact`): a row matches `brand` when `orgs.fold(row.brand) == orgs.fold(brand)`, or `fold(brand)` equals the fold of a catalog name variant of `row.brand` (via `find_sponsor`), or `brand.lower().lstrip("@")` is in `row.handles`. Excludes `opted_out`, `bounced`. Order: `verified` first, then kind `generic`, `agency`, `person`, then newest `found_at`, then lowest id.

- [ ] **Step 1: Tests** in `test_brand_contacts.py`:
  - `test_import_writes_unverified_rows`; `test_linkedin_source_is_rejected` (also `www.linkedin.com`, `ro.linkedin.com`; warning names the row); `test_non_http_source_is_rejected`; `test_missing_fields_are_rejected`;
  - `test_reimport_keeps_status`: import, `set_status(..., "opted_out")`, import again with a new `foundAt` → status still `opted_out`, `found_at` updated;
  - `test_contact_matches_by_handle`: row `brand="Lidl", handles=["lidlromania"]` → `best_contact(conn, org, "lidlromania")` returns it;
  - `test_contact_matches_folded_name`: `"LIDL"` finds `"Lidl"`;
  - `test_verified_beats_unverified_and_generic_beats_person`;
  - `test_opted_out_and_bounced_are_never_best` → `None`.
  In `test_brand_contacts_api.py`: `test_patch_sets_status`; `test_patch_other_org_is_404`; `test_opportunity_carries_its_contact` (seed a campaign + opportunity with `save_scan`, then `GET /api/radar/opportunities` shows `contact.value`).
- [ ] **Step 2: Run** `uv run pytest tests/test_brand_contacts.py tests/test_brand_contacts_api.py -q` → FAIL.
- [ ] **Step 3: Implement** table, service, router, script (`uv run python -m scripts.import_contacts --org <slug>`, following the existing scripts' argument style), the ingest hook and `contact` on opportunities.
- [ ] **Step 4: Run** both files plus `tests/test_radar_api.py tests/test_radar_store.py -q` → PASS.
- [ ] **Step 5: Commit** `Brand contacts from the Chrome export, unverified until a rep says so (#114)`.

### Task 5: "Pitch this brand" opportunities and Build

**Files:**
- Modify: `backend/app/models/db.py` (`ADDED_COLUMNS` += `("opportunities", "kind", "TEXT NOT NULL DEFAULT 'competitor'")`)
- Modify: `backend/app/services/radar.py` (`OpportunityDraft.kind`, `save_scan`, `_opportunity_from_row`)
- Modify: `backend/app/graphs/radar.py` (`score_opportunities`, `build_counter_brief` → branch on kind)
- Test: `backend/tests/test_radar.py`, `backend/tests/test_radar_counter.py`

**Interfaces:**
- Produces: `OpportunityDraft.kind: OpportunityKind = "competitor"`; `build_same_brand_brief(conn, org_id, opportunity, campaign, media_base, cfg) -> CounterBrief` called by `build_counter_brief` when `opportunity.kind == "same_brand"`.

- [ ] **Step 1: Tests** in `test_radar.py`:
  - `test_each_campaign_has_one_same_brand_opportunity` (catalog brand with 2 competitors → 3 opportunities, exactly one `same_brand` with `brand == campaign brand`, `is_active is True`);
  - `test_brand_outside_catalog_gets_only_same_brand` (replaces `test_brand_outside_catalog_has_no_opportunities`: 1 opportunity, kind `same_brand`, tier `mid`, category = the posts' category);
  - `test_same_brand_score_uses_the_campaign` (equals `opportunity_score(campaign views, max views, campaign tier, days since last post, cfg)`);
  - `test_same_brand_of_partner_has_no_partner_flag` (`campaign_brand_is_partner is False` on the `same_brand` row);
  - `test_rescan_keeps_same_brand_id` (`save_scan` twice → same id).
  In `test_radar_counter.py`:
  - `test_same_brand_brief_targets_the_campaign_brand` (brief `brand` = campaign brand, `budget_eur == counter_budget(spend)`, objectives[0] == `"Continue <brand>'s creator campaign with new faces"`, objectives[1] starts `"Angle that worked: "` when there is an angle);
  - `test_same_brand_build_blocks_no_campaign_creator` (no campaign creator in the blocked findings);
  - `test_competitor_build_unchanged` (existing behaviour, kind `competitor`).
- [ ] **Step 2: Run** `uv run pytest tests/test_radar.py tests/test_radar_counter.py -q` → FAIL.
- [ ] **Step 3: Implement.** `why_now` for `same_brand`: `"<brand> paid <creator names> for <n> post(s) from <first> to <last>; offer them our roster next."` (numbers and dates from code).
- [ ] **Step 4: Run** the two files plus `tests/test_radar_graph.py tests/test_radar_api.py -q` → PASS.
- [ ] **Step 5: Commit** `Radar: pitch the campaign brand itself, not only its competitors (#114)`.

### Task 6: Pitch email for `same_brand` and the named-person notice

**Files:**
- Modify: `backend/app/services/pitches.py` (`same_brand_source`, notice)
- Modify: `backend/app/api/pitches.py` (pick the source by opportunity kind; append the notice)
- Modify: `backend/app/prompts/pitch_email.md` (a `same_brand` branch keyed on a `pitch_kind` fact)
- Test: `backend/tests/test_pitches.py`, `backend/tests/test_pitches_api.py`

**Interfaces:**
- Produces:
  - `same_brand_source(campaign: Campaign, opportunity: Opportunity | None, sender: str) -> PitchSource` with facts `sender`, `brand`, `category`, `pitch_kind="same_brand"`, `creators`, `creator_count`, `first_seen`, `last_seen`, `angle`, `key_messages`, and `total_views`/`budget_eur` only when non-zero. No `competitor_brand`, no `estimated_competitor_spend_eur`. `campaign_source` adds `pitch_kind="competitor"`.
  - `person_notice(contact: BrandContact | None) -> str | None`: the Global Constraints text when `contact.kind == "person"` and `contact.status != "verified"`, else `None`.

- [ ] **Step 1: Tests:** `test_same_brand_source_has_no_competitor_facts`; `test_person_notice_text` (exact string with the source URL); `test_no_notice_for_generic_or_verified`; API: `test_same_brand_pitch_uses_same_brand_source` (FakeClient sees `pitch_kind: same_brand`); `test_pitch_body_ends_with_notice_for_person_contact` (for both a campaign pitch and an offer pitch).
- [ ] **Step 2: Run** `uv run pytest tests/test_pitches.py tests/test_pitches_api.py -q` → FAIL.
- [ ] **Step 3: Implement.** The notice is appended by code after `fill`, on its own paragraph. The prompt's `same_brand` branch: congratulate on the campaign, propose roster creators for the next wave, may name the outside creators, never claims to represent them.
- [ ] **Step 4: Run** the two files → PASS.
- [ ] **Step 5: Commit** `Pitch email for the campaign brand, notice for named contacts (#114)`.

### Task 7: Radar UI — story evidence, opportunity kind, contact row

**Files:**
- Modify: `frontend/lib/radar.ts` (+ `frontend/lib/radar.test.ts`)
- Modify: `frontend/components/radar/OpportunityCard.tsx`, `frontend/components/radar/CampaignCard.tsx`, `frontend/components/EvidenceViewer.tsx`
- Create: `frontend/components/radar/ContactRow.tsx`, `frontend/components/radar/ContactRow.test.tsx`
- Test: `frontend/components/radar/RadarFeed.test.tsx`

**Interfaces:**
- Consumes: types from Task 1 (`components["schemas"]["BrandContact"]`, `Opportunity.kind`, `Exposure.is_story`); `api.PATCH("/api/brand-contacts/{contact_id}", …)` with `unwrap` as `ScanButton` does.
- Produces (`lib/radar.ts`): `export type BrandContact`; `OPPORTUNITY_KIND_LABEL: Record<Opportunity["kind"], string>` = `{ same_brand: "This brand", competitor: "Competitor" }`; `BUILD_LABEL` = `{ same_brand: "Build pitch", competitor: "Build counter-campaign" }`; `CONTACT_STATUS_LABEL` = `{ unverified: "Unverified", verified: "Verified", bounced: "Bounced", opted_out: "Opted out" }`; `groupOpportunities` sorts `same_brand` before competitors, then by score.

- [ ] **Step 1: Tests.** `radar.test.ts`: `groupOpportunities puts same_brand first`. `ContactRow.test.tsx`: shows value, kind, "Unverified" badge and a "Source" link with `target="_blank"` and `rel="noreferrer"`; "Mark opted out" calls PATCH with `{status: "opted_out"}` and the row then shows "No contact found yet"; a PATCH error keeps the contact and shows an error line; `contact={null}` shows "No contact found yet". `RadarFeed.test.tsx`: with the Task 1 mocks, a `same_brand` card shows "This brand" and "Build pitch"; a story evidence item shows a "Story" badge.
- [ ] **Step 2: Run** `pnpm --dir frontend test lib/radar.test.ts components/radar` → FAIL.
- [ ] **Step 3: Implement.** `ContactRow` keeps the contact in local state; menu items: Mark verified, Mark bounced, Mark opted out (bounced/opted out remove it). `OpportunityCard` renders the kind label, `BUILD_LABEL` on `BuildButton`, and `ContactRow`. `CampaignCard` evidence items show the platform and a "Story" badge. `EvidenceViewer` for `is_story`: shows the saved screenshot and the line `Story, captured <date>; the original has expired.`
- [ ] **Step 4: Run** the same test command → PASS; `pnpm --dir frontend exec eslint <touched files>`; `pnpm --dir frontend typecheck`.
- [ ] **Step 5: `/impeccable audit`** on the Radar screen with `pnpm dev`; fix what it flags in these components.
- [ ] **Step 6: Commit** `Radar UI: story evidence, pitch this brand, brand contact (#114)`.

### Task 8: Real data and acceptance

No code. Proves #114's acceptance criteria on real data.

- [ ] **Step 1:** Add the CEO's example creators to the watchlist (existing flow).
- [ ] **Step 2:** With Claude in Chrome on the neutral account, export their Instagram stories and posts, then TikTok, to the formats in the spec (stories: `data/imports/chrome/stories/<platform>/<handle>.json` + `data/imports/chrome/<platform>/screens/story-<id>.png`).
- [ ] **Step 3:** Export contacts for **every opportunity brand**: each detected campaign brand and each of its competitors in the feed, to `data/imports/chrome/contacts/brands.json` (own pages, Instagram contact button, agency; never LinkedIn). Check: every opportunity card in the feed shows a contact or "No contact found yet" only where none was public.
- [ ] **Step 4:** Ingest, Layer 1, `POST /api/radar/scan`. Check in the UI: ≥1 Instagram story campaign whose screenshot opens; ≥3 campaigns from one creator; each with "This brand" first; "Build pitch" opens a Deal Room in under 60 s; ≥5 brands show an unverified contact with a working source link; opting one out hides it after reload.
- [ ] **Step 5:** `SELECT source_url FROM brand_contacts` shows no LinkedIn URL. `pnpm data:push`.
- [ ] **Step 6:** Tick #114's checklist (`gh issue edit`), open the PR with `Closes #114`, report the link and stop.

---

Tasks 9–11 were added after the first real run (spec section 8). Task 8's acceptance run
finishes after them.

### Task 9: Instagram reach estimate

**Files:** `config/pricing.yaml`, `app/services/pricing.py` (+ `app/config.py` model),
`app/models/db.py` (`creators.instagram_followers`, `campaigns.views_estimated`),
`app/services/ingest.py` (profiles file), `app/graphs/radar.py`, `app/services/radar.py`,
`app/models/schemas.py` (`Campaign.views_estimated: bool | None = None`), `pnpm types`.
Tests: `test_pricing.py`, `test_ingest.py`, `test_radar.py`.

- [ ] `estimated_post_views(12_000, is_story=False) == 1_200`, story `== 600`; 0 followers → 0.
- [ ] Ingest reads `profiles/instagram.json` and sets `instagram_followers` for the handle.
- [ ] A paid Instagram post with no views and a creator with followers clusters with
  estimated views, a non-zero spend and `views_estimated` true; with views, unchanged.
- [ ] `why_now` says "on <day>" when the first and last day are the same.

### Task 10: Unconfirmed leads (backend)

**Files:** `app/services/content.py` (`ad_decision`, `ad_reason`, `ad_brand`),
`app/models/db.py`, `app/services/instagram_import.py`, `app/services/story_import.py`,
`app/services/tiktok_apify.py`, new `app/services/radar_leads.py`, `app/api/radar.py`
(`GET /api/radar/leads`), schemas `LeadEvidence`, `RadarLead`, mock
`contracts/mocks/radar_leads.json`, `pnpm types`. Tests: `test_radar_leads.py`,
`test_story_import.py`, `test_instagram_import.py`.

- [ ] `lead_brand` follows the spec order for stories and posts.
- [ ] A suspected story of an outside creator is a lead with its screenshot URL and contact.
- [ ] Not a lead: a roster creator's item, an item with a ledger row, `none`, no brand guess,
  older than the window, another org's item.
- [ ] Two creators' items for one brand group into one lead; a catalog brand shows its name.

### Task 11: Unconfirmed leads and estimates (frontend)

**Files:** `frontend/lib/radar.ts`, `frontend/components/radar/LeadCard.tsx`,
`RadarFeed.tsx`, `CampaignCard.tsx`, tests beside them.

- [ ] The feed shows an "Unconfirmed leads" section with "Not confirmed: no paid label", the
  evidence links, story screenshots and the contact row; no Build or pitch button.
- [ ] A campaign with `views_estimated` shows "~N views (estimate)".
