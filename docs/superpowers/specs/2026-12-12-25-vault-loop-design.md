# Vault loop: analyze, slot review and publish (issue #25) — Design


### Intent
Close the Vault loop, which is Gate G3 and AC-08. A production's script becomes priced slots. A human approves them and publishes, and from then on they are inventory that inbound offers sell in Tier 2.

### Goals
- `POST /api/productions/{id}/analyze` streams one event per step and ends with the full `ProductionAnalysis`. `GET /api/productions/{id}` returns the same analysis.
- `PATCH /api/slots/{id}` approves, rejects or reprices a slot, and the change persists.
- `POST /api/productions/{id}/publish` publishes only approved slots, returns their IDs, and is idempotent.
- `GET /api/vault` lists the org's Vault slots and supports the category, status and production filters.
- AC-08 holds with no restart.

### Non-goals
- Cast conflict, sponsor match and rewrites (#26). Previews and internal slots (#27); `internal_slots` stays `[]`.
- Frontend wiring (#28–#31).
- Unpublishing.

### Anti-goals
- A slot shows up in another org's Vault or Tier 2.
- A slot is published twice, or publish flips a draft or rejected slot.
- Re-running analyze wipes slots a human already approved or published.

### Approaches
- **Chosen:** a linear LangGraph over #24's functions, with the full analysis in the last SSE event (`ProductionAnalyzeEvent`). Raul chose the full analysis in the event, which matches the issue text and the `AnalyzeUrlEvent` precedent.
- **Rejected:** a final event with only `result_id`, after which the client calls GET. It needs no contract change, but it reads the issue's wording loosely.
- **Rejected:** stacking on the unmerged #24 and #18 branches. Raul chose to plan now and branch from main after both merge.

### Decisions
1. **(Raul)** Branch from `origin/main` after #24 and #18 are merged.
2. **(Raul)** Add `ProductionAnalyzeEvent(RunEvent)` with `result: ProductionAnalysis | None = None`. Only the final `save_slots` `done` event sets `result` and `result_id` (the production ID). This changes `schemas.py`, `contracts/openapi.json` and `frontend/lib/types.ts` (via `pnpm types`), and the mock fixture `events_production_analyze.json` gets a `result` on its last event. The frontend's `lib/sse.ts` still finds `result_id`, so it doesn't break.
3. **(my call) Scenes are stored.** A new column, `productions.scenes_json TEXT` (nullable, added through `ADDED_COLUMNS`), holds `list[SceneAnalysis]`. Before the first analyze, GET returns `scenes: []` and `slots: []`.
4. **(my call) Re-analyze keeps human decisions.** `save_slots` deletes the production's slots with status `draft` or `rejected`, then inserts the new opportunities as `draft`, skipping any whose `(scene_number, category)` matches a slot it kept (approved, published, reserved or sold). Scenes are overwritten. Nothing is saved if the run was cancelled.
5. **(my call) PATCH rules.**
   - Approve, reject and reprice work only on `draft`, `approved` and `rejected` slots. Any other status → 409.
   - Approving a slot with `safety_flag` → 409 ("unsafe slots can't be approved").
   - `value_eur` must be > 0 and is rounded to cents → 422 otherwise.
   - A body with both fields null → 422.
   - Another org's slot → 404.
6. **(my call) Publish** runs `UPDATE … SET status='published' WHERE status='approved'` for this production (org-checked → 404) and returns the IDs it changed, sorted. A second call returns `[]`.
7. **(my call) Vault listing.**
   - With no `status` filter, the Vault lists the org's `published`, `reserved` and `sold` slots, since the Vault is inventory. A `status` filter narrows the list to that one status, and any status is allowed.
   - `category` is matched case- and accent-insensitively (`orgs.fold`, as `query_vault` does).
   - Flagged slots are listed (sales sees them), but `query_vault` keeps them out of offers.
   - Order: production ID, then scene number, then slot ID.
8. **(my call) Budget recovery.**
   - `covered_eur` is the sum of `value_eur` over non-internal slots with status `approved`, `published`, `reserved` or `sold`.
   - `approved_slots` is the count of those slots.
   - `percent = round(covered / budget * 100, 1)`, and 0.0 when the budget is 0.
9. **(my call) Analyze errors.** An unknown or foreign production → 404 before the stream starts. A step failure → an `error` event, as `stream_events` does. The LLM client is `Depends(fast_llm)`.
10. **(my call) Step names** follow the existing fixture and the plan: `split_scenes`, `detect_opportunities`, `price_slots`, `save_slots`. #26 and #27 insert their steps before `save_slots`.

### Left to the builder
How SQL rows map to `Production` (entity name join, cast from `cast_json` as the `CastMember` shape at `schemas.py:345`), the detail strings for each step, and helper names inside modules.

