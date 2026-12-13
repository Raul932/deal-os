# Vault pictures: Implementation Plan (issue #191)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> Repo rules override the skills: no reviewer subagents, no test runs while building (write the tests, commit, the review pipeline runs them), open the PR and stop. Raul says which tasks run and when.

**Goal:** Every Vault card shows a picture made automatically, the fit score spreads over a real scale, and the demo data set holds six believable productions with a mix of Available, Reserved and Sold slots, more own assets and catalog tracks.

**Architecture:** A new backend service decides which picture each Vault slot should show (buyer's product, else first suggested brand with a product image, else an unbranded scene still) and makes missing ones in a background job, started at publish and whenever the Vault is read. The scene prompt gets a scoring rubric. A repeatable seed command drives the app's own API in-process (as `scripts/run_brief.py` does) to build the demo data on any `DATA_DIR`.

**Tech Stack:** FastAPI, SQLite, Pydantic v2, Gemini image model (`gemini-3.1-flash-image`), Pillow; Next.js 16, TypeScript, Tailwind 4.

**Spec:** the Design section below. Task 0 copies it to `docs/superpowers/specs/2026-12-13-<issue#>-<slug>-design.md` and this plan to `docs/superpowers/plans/…` as `CLAUDE.md` requires.

Issue #191 is one of three built from one approved plan (#191 Vault pictures, #192 fit rubric, #193 demo seed). The design below is shared by all three.

Spec: `docs/superpowers/specs/2026-12-13-191-vault-pictures-design.md`

## Global Constraints

- No test runs while building: write the tests, commit, stop. No `pnpm check`, no pytest, no `next build`. `pnpm types` still runs when a response model changes.
- No reviewer subagents. Open the PR with "Closes #N" and stop: no merge, no CI watching.
- Real-data runs of unmerged work use `DATA_DIR=<scratch copy>`, never `D:\Hackstage\deal-os\data\deal_os.db` and never `deal-os-latest-data` before Raul says so.
- `backend/app/models/schemas.py` and `contracts/` are shared files: Raul tells Emanuel before PR 1 opens.
- Python only through `uv run` from `backend/`. Read `frontend/AGENTS.md` before frontend code.
- Every image call goes through `generate_image_cached` (cache under `data/cache/images`). Every picture is stamped "Concept preview".
- Never present mock data as live: every slot, score, price and deal in the demo comes from the real pipeline. Only the script texts and three events are invented, and Raul approves them.
- Copy: "Making preview…", "Scene still", "Concept preview · {brand}", "No preview yet".
- Seed never deletes without `--clean-copies`; without it, it prints what it would delete.

## Review Focus

1. Opening the Vault with the image model down: the page must load at once, cards fall back to "No preview yet", and the model is not called again on every refresh (10-minute cooldown). Test in Task 2.
2. Two Vault reads at the same moment must not make the same picture twice (in-flight claim). Test in Task 2.
3. A slot sold to a brand that is blocked on that slot or has no product image: the still, not an error and not a rival's product. Test in Task 2.
4. `DEMO_MODE=1` with a picture not in the cache: no 500 on `GET /vault/overview`, card stays without a picture. Test in Task 3.
5. Seed run twice: no second production, deal, event or track. Test in Task 7 for the pure helpers; checked by a second real run in Task 9.


---

# PR 1: Vault pictures (`be/<N1>-vault-pictures`, branched from `be/<N2>-fit-rubric`; built after Task 5)

## Task 1: Unbranded scene still

**Files:**
- Modify: `backend/app/services/images.py`, `backend/app/services/previews.py`, `backend/app/models/db.py`, `backend/app/models/schemas.py`, `backend/app/services/vault.py`
- Create: `backend/app/prompts/scene_still.md`
- Test: `backend/tests/test_images.py`, `backend/tests/test_previews.py`

**Interfaces (produces):**
- `ImageClient.generate_image(self, prompt: str, reference_png: bytes | None) -> bytes`: with `None` the Gemini body holds only the text part.
- `images.generate_image_cached(prompt: str, packshot: bytes | None, client: ImageClient) -> bytes`: cache request key `packshot_sha256` is `None` without a packshot.
- `images.still_prompt(scene: Scene | SceneAnalysis, characters: list[str], category: str, variant: PreviewVariant) -> str`: loads `scene_still` with `scene_heading`, `scene_description` (cut to `MAX_SCENE_CHARS`), `characters`, `product` (`category.replace("_", " ")`), `placement` (`PLACEMENTS[variant]`).
- `previews.card_variant(level: IntegrationLevel | None) -> PreviewVariant`: `"subtle"` for `"subtle"`, else `"hero"`.
- `previews.generate_still(conn, org_id: int, slot_id: int, media_base: str, client: ImageClient) -> str`: returns the still's URL. Saves `media/previews/slot-{slot_id}-still.png` (stamped), writes the path to `placement_slots.still_path`. A second call with the file present returns the URL without calling the model. `PreviewError` 404 / 409 exactly as `generate_preview` (other org, internal, unsafe, rejected, scene not saved).
- DB: `("placement_slots", "still_path", "TEXT")` appended to the added-columns tuple in `db.py`.
- `Slot.still_url: str | None = None`, set in `vault.slot_from_row` as `media_base + row["still_path"]` when the column holds a path.

`backend/app/prompts/scene_still.md` (exact):

```
Cinematic film still, 16:9, natural light matching: {scene_heading}.
{scene_description}. Characters: {characters}, faces not identifiable,
no real people. Show a generic, unbranded {product} product
{placement}.
No logos, no brand names, no readable text on the product.
No text overlays.
```

- [ ] **Step 1: tests.** In `test_images.py`: `test_generate_image_cached_without_packshot` (fake client receives `None`; a second call hits the cache; a call with a packshot is a different cache entry); `test_still_prompt_names_category_not_brand` (`"soft drinks"` in the prompt for `soft_drinks`, `"unbranded"` in it). In `test_previews.py`, reusing the `slot_ids`, `fake` fixtures and updating `FakeImages.generate_image` to `reference_png: bytes | None`: `test_still_is_made_once_and_stamped` (one model call with reference `None`, file exists, differs from `RAW`, second call makes no model call, `GET /api/vault` returns `still_url` ending `slot-{id}-still.png`); `test_still_refused_for_unsafe_internal_rejected` (409 each); `test_still_other_org_is_404`.
- [ ] **Step 2: implement.** Move the row checks and the scene/characters lookup of `generate_preview` into a private helper both functions use; behaviour of `generate_preview` unchanged.
- [ ] **Step 3: commit.**

## Task 2: Which picture a slot wants, and the job that makes it

**Files:**
- Create: `backend/app/services/vault_images.py`
- Test: `backend/tests/test_vault_images.py`

**Interfaces:**
- Consumes: `previews.generate_preview`, `previews.generate_still`, `previews.card_variant`, `images.packshot_path(org_id, brand)`, `vault.INVENTORY`, `orgs.fold`.
- Produces:

```python
FAILED_COOLDOWN_S = 600
WORKERS = 2

@dataclass(frozen=True)
class Want:
    slot_id: int
    brand: str | None        # None: the unbranded scene still
    variant: PreviewVariant

def want_for(slot: VaultSlot, has_image: Callable[[str], bool]) -> Want | None
def shown(slot: VaultSlot, want: Want | None) -> tuple[str | None, str | None]   # (image_url, image_brand)
def is_pending(want: Want) -> bool
def claim(wants: Iterable[Want]) -> list[Want]
def run(org_id: int, wants: Sequence[Want], media_base: str, client: ImageClient) -> None
def decorate(org_id: int, slots: Sequence[VaultSlot]) -> tuple[list[VaultSlot], list[Want]]
```

Rules:
- `want_for`: `None` for an internal or unsafe slot or a status outside `INVENTORY`. Holder = the first deal with `hold == "sold"`, else the first with `hold == "reserved"` (`slot.deals` is newest first). With a holder: its brand if `has_image(brand)` and the brand is not in `slot.blocked_brands` (folded compare), else the still. Without a holder: the first of `slot.suggested_brands` with `has_image`, else the still. Variant from `card_variant(slot.integration_level)`.
- `shown`: for a brand want, the slot's preview of that brand (folded), the wanted variant first, any variant otherwise; if none yet, the still (`slot.still_url`, brand `None`). For a still want: `(slot.still_url, None)`. `(None, None)` for no want.
- A want is *met* when `shown` returns a picture for exactly what it asks (a brand want is not met by the still).
- `claim`: under a lock, keeps the wants that are not in flight and did not fail within `FAILED_COOLDOWN_S` (monotonic clock), marks them in flight, returns them.
- `run`: at most `WORKERS` at a time, each on its own connection (`closing(connect())`). Brand want → `generate_preview`; a `PreviewError` there (blocked, no packshot) falls back to `generate_still`. Still want → `generate_still`. Any `LlmError`, `CacheMissError`, `PreviewError`, `OSError` is logged and stamps the want as failed. Always releases the claim. Never raises.
- `decorate`: computes each slot's want (`has_image` = `packshot_path(org_id, b) is not None`, looked up once per brand), returns the slots with `image_url`, `image_brand`, `image_pending=is_pending(want)` set, and the list of unmet wants.

- [ ] **Step 1: tests** (pure functions with hand-built `VaultSlot`s; `run` with the `conn`, `org`, `slot_ids` fixtures and a `FakeImages`):
  - `test_want_buyer_brand_when_sold`, `test_want_reserved_newest_deal`, `test_want_first_suggested_with_image` (first suggested brand has no image, second has: the second), `test_want_still_when_no_brand_has_image`, `test_want_still_when_buyer_has_no_image` (suggested brands with images are ignored), `test_want_still_when_buyer_blocked`, `test_no_want_for_internal_unsafe_draft`.
  - `test_shown_prefers_wanted_variant`, `test_shown_falls_back_to_still_while_brand_preview_missing`.
  - `test_claim_skips_in_flight` (second `claim` of the same want returns `[]`; after `run` it can be claimed again only if still unmet).
  - `test_failed_want_waits_for_cooldown` (fake client raising `LlmError`: `run` does not raise; `claim` returns `[]` until the clock, monkeypatched, passes 600 s).
  - `test_run_makes_brand_preview_and_still` (files exist, slot row holds the preview and `still_path`).
  - `test_run_falls_back_to_still_on_preview_error`.
- [ ] **Step 2: implement.**
- [ ] **Step 3: commit.**

## Task 3: Overview and publish start the job

**Files:**
- Modify: `backend/app/models/schemas.py` (`VaultSlot`), `backend/app/services/vault_overview.py`, `backend/app/api/vault.py`, `backend/app/api/productions.py`, `contracts/mocks/vault_overview.json`
- Generated: `contracts/openapi.json`, `frontend/lib/types.ts` (`pnpm types`)
- Test: `backend/tests/test_vault_overview.py`, `backend/tests/test_productions_api.py`

**Interfaces:**
- `VaultSlot` gains `image_url: str | None = None`, `image_brand: str | None = None`, `image_pending: bool = False`.
- `vault_overview.overview(conn, org_id, media_base) -> VaultOverview` returns decorated slots (`vault_images.decorate`). New `vault_overview.unmet_images(conn, org_id, media_base) -> list[Want]`.
- `GET /api/vault/overview` and `POST /api/productions/{id}/publish` take `background: BackgroundTasks` and `client: Annotated[ImageClient, Depends(image_gen)]`; each calls `vault_images.claim(unmet)` and, when it returns wants, `background.add_task(vault_images.run, org.id, claimed, media_base, client)`. The overview response marks the slots just claimed `image_pending=True`. `vault_slot` and `update_vault_slot` responses are decorated too (no job started there).

- [ ] **Step 1: tests.** `test_overview_makes_missing_pictures` (published slot, packshot for its suggested brand, `FakeImages`: first `GET` answers with `image_pending` true and `image_url` null; the test client has run the background job, so the second `GET` has `image_url` ending `-hero.png`, `image_brand` the brand, `image_pending` false, and the fake was called once); `test_overview_still_without_packshot` (`image_brand` null, URL ends `-still.png`); `test_overview_survives_image_failure` (failing fake: both `GET`s are 200, `image_url` null, the fake is called once across the two reads); `test_overview_demo_mode_cache_miss` (`DEMO_MODE=1`, empty cache: 200, no picture); `test_publish_starts_pictures` (after `POST …/publish` the next overview already has `image_url`).
- [ ] **Step 2: implement, run `pnpm types`, update the mock with the three fields.**
- [ ] **Step 3: commit** (generated files included).

## Task 4: Cards show the picture and wait for it

**Files:**
- Modify: `frontend/components/vault/VaultSlots.tsx`, `frontend/components/vault/VaultBoard.tsx`
- Create: `frontend/lib/use-refresh-while.ts`
- Test: `frontend/components/vault/VaultSlots.test.tsx`, `frontend/lib/use-refresh-while.test.ts`

**Interfaces:**
- `useRefreshWhile(active: boolean, intervalMs: number): void`: calls `router.refresh()` every `intervalMs` while `active`; clears the timer when `active` turns false or on unmount.
- `VaultBoard`: `useRefreshWhile(overview.slots.some((s) => s.image_pending), 4000)`.
- `Preview` in `VaultSlots.tsx` (card and compact row): shows `slot.image_url` when set, with the label `Concept preview · {image_brand}` or `Scene still` (label hidden in the compact row); alt text `{image_brand} concept preview` or `Scene still`. Without a picture: a spinning `Loader2` and "Making preview…" when `slot.image_pending`, else the clapperboard and "No preview yet". `newestPreview` is removed.

- [ ] **Step 1: tests.** `VaultSlots.test.tsx`: brand picture shows label "Concept preview · Glovo"; still shows "Scene still"; pending without picture shows "Making preview…"; neither shows "No preview yet"; a slot with `previews` but no `image_url` shows no picture (the server decides). `use-refresh-while.test.ts` with fake timers: refresh called after 4000 ms while active, not after it turns false.
- [ ] **Step 2: implement.**
- [ ] **Step 3: commit, push, `gh pr create` with "Closes #N1". Stop.**


## Verification

- Tests are written in every task and run by the review pipeline, not locally.
- PR 1: on a scratch copy with one published slot, open `/vault`: the card says "Making preview…" and turns into a picture within a minute without a reload; stop the backend's network (or set a wrong image model) and reload: the page still loads.
- PR 2: Task 5 step 3.
- PR 3: Tasks 8 and 9 (two seed runs, the report, the browser check, Raul's look at the product images).

## Calls made while building

- The three `VaultSlot` fields are added in Task 2, not Task 3: `decorate` sets them. `pnpm types` still runs in Task 3.
- A brand want counts as met when any variant of that brand's preview exists (one sales made by hand in the slot panel is shown), not only the wanted variant.
- A brand want that falls back to the still (the brand became blocked or lost its image) waits out the 10-minute cooldown like a failure, so the card does not stay "Making preview…" and the page does not refresh forever.
- `run` also catches any unexpected exception, logs it and puts the wants on cooldown: a bug must not leave a claim in flight.
- `vault_images.reset()` and an autouse fixture in `tests/conftest.py` clear the process-wide claims between tests (slot IDs repeat across test databases).
- `test_publish_starts_pictures` lives in `tests/test_vault_overview.py` with the other picture tests, not in `test_productions_api.py`.
- The mock `contracts/mocks/vault_overview.json` also gets `still_url` (null).
