# Cast conflicts, sponsor matching and rewrites (issue #26) — Design

Plan: `docs/superpowers/plans/2026-12-12-26-cast-conflicts-sponsors-rewrites.md`.

## Context: what #26 is and why

The cast conflict is the Production demo moment. Theo Zeciu (Global Records Group, org 1) has a real Wolt `paid_ad` from 2026-12-09, inside Wolt's 60-day cooldown. When he is in Script A's cast, the scene 1 food-delivery slot shows Glovo, Bolt Food and Uber Eats as blocked, with his post as proof. Wolt is proposed as the incumbent, High-Conversion match. Selly's Coca-Cola post (2026-12-08) gives a second conflict that blocks Pepsi. Rewrites show the director the scene with the brand in it, Before / After, so they can approve on the spot.

#24 built split → detect → price. #25 builds the analyze SSE run, `save_slots`, review and publish. #26 adds the next three graph steps from the plan (`price_slots → cast_conflict_check → sponsor_match → generate_rewrites`) and wires them into #25's graph. #27 runs alongside `generate_rewrites` with previews and internal slots.

## Decisions (Raul, 2026-12-12)

1. **Wait for #25, then wire in.** #26 branches from #25's branch. It adds its steps to #25's analyze graph and slot save in the same PR, so AC-06 is measured on the real analyze endpoint.
2. **The strong tier is Claude, through `ANTHROPIC_API_KEY`.** A new `ClaudeClient` sits behind `client_for("strong")`. Its model is `claude-opus-5-5`, overridable with `CLAUDE_STRONG_MODEL`.

## My calls (correct me)

- **Conflicts block a whole production category.** A cast member's active paid deal blocks the incumbent's rivals on every slot in the incumbent's category, whichever character the slot belongs to. This follows the acceptance criterion: "the slots in that brand's category list its competitors as blocked".
- **Rivals** are the incumbent's catalog `competitors` plus every catalog brand that lists the incumbent as a competitor, resolved to canonical catalog names. The incumbent itself is never blocked.
- **Cooldown** is the incumbent's catalog `cooldown_days`, or 60 (`DEFAULT_COOLDOWN_DAYS`) if the brand is not in the catalog. Age is `severity.age_days`, so the count matches the creator profile and the inbound audit. A post on the last cooldown day still blocks.
- **Affinity** means a cast `paid_ad` in the last 180 days (`AFFINITY_WINDOW_DAYS`), so every in-cooldown incumbent is an affinity brand. Organic mentions don't count.
- **One SQL query** reads the whole cast's paid exposures (`EXPOSURE_SELECT … WHERE c.org_id = ? AND b.creator_id IN (…) AND b.exposure_type = 'paid_ad'`). The catalog is read once with `list_sponsors` and matched in memory with `fold` on brand and name variants.
- **Sponsor ranking (top 3 per slot):**
  - Which brands: catalog brands whose `category` equals the slot's, minus the blocked ones.
  - Order: affinity first, then budget tier (high, mid, low), then brand name.
  - Audience fit is left out: no catalog brand has a `target_audience` (0 of 68 in org 1), so there is nothing to compare the cast against. Phase 5 can add it.
  - Each `SuggestedBrand.reason` is one plain line: the affinity post, or "{category} sponsor, {tier} budget".
- **One rewrite per slot, for its top suggested brand.** A slot gets no rewrite (`rewrite` is None) when:
  - it has no suggested brand;
  - its spot is safety-flagged;
  - the model call fails (`LlmError`, logged).
- **Rewrite validation, after the model.** A rewrite is rejected (the slot gets no rewrite) when:
  - any `original_lines` entry is not found in the scene (whitespace collapsed with #24's `normalize_ws`, as #24 matches source lines);
  - the speaker cue lines in `original_lines` are not all in `subtle_lines` and in `hero_lines`, in the same order.

  A speaker cue is a line that is only an upper-case name, with an optional trailing parenthetical such as `(CONT'D)`.
- **Rewrites run in parallel**, `ThreadPoolExecutor(max_workers=8)`, one strong call per slot.
- **Claude request:**
  - `max_tokens` 16000;
  - `output_config.format` is a `json_schema`, with `additionalProperties: false` added to every object in the Pydantic schema;
  - `output_config.effort` is `"low"`: short rewrites, and the 15 s budget of AC-06;
  - server-side refusal fallback (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`);
  - `stop_reason == "refusal"` raises `LlmError`.

  Answers are cached by `call_llm` as usual: `model_id` is part of the key.
- **No shared files change.** `Slot` already has `suggested_brands`, `blocked_brands` and `rewrite`. `placement_slots` already has their JSON columns. `ANTHROPIC_API_KEY` is already in `.env.example`, and `CLAUDE_STRONG_MODEL` stays optional and undocumented, like `GEMINI_FAST_MODEL`. Only `backend/pyproject.toml` and `backend/uv.lock` change (`uv add anthropic`), which is Dev 1's lane.

## Non-goals

- Previews and internal slots (#27).
- Audience fit in sponsor ranking (no data).
- "Move the prop to another character" suggestions.
- The frontend chips, banner and Before / After view (Dev 2).

## Acceptance criteria → tasks

| AC (issue #26) | Task |
|---|---|
| A cast member's real `paid_ad` inside the cooldown blocks its competitors on that category's slots, each with the exposure as evidence; the whole cast is read in one SQL query | 3, 6 |
| Brands that recently worked with the cast come back as affinity brands, the conflict's incumbent among them | 3 |
| `sponsor_match` test: at most 3 brands per slot, all from the org's catalog in the slot's category, none blocked | 4 |
| `generate_rewrites` test: a rewrite whose original lines are not in the scene is rejected, and the slot has no rewrite | 5 |
| An accepted `SceneRewrite` keeps the speaker names in its subtle and hero lines | 5 |
| AC-06: Script A with the demo creator gives ≥ 4 slots, 1 real cast conflict with evidence, Before / After rewrites in < 15 s; duration logged in the issue | 6 |
