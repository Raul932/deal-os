# Script-to-Sponsors: drop a script, background analysis, cast on results (issue #116, design)

Issue: #116 · Plan: `docs/superpowers/plans/2026-12-12-116-script-background.md` · Mockup: https://claude.ai/artifact/XAywXf9jmJ22r8RYUR1BU2 (private to Raul)

## Intent

A producer drops a script and walks away. The app reads what it can from the script, analyzes
it on the server, and tells the producer when the slots are ready, wherever they are in the
app. What a script cannot say (budget, who plays whom) is optional and set later, on the
results, where its effect is visible. Raul wants this for the demo: today's form turns the
feature's best moment into paperwork, and the run dies if you leave the page.

## Goals

- One action to start: drop or choose a file. No form, no Analyze button.
- The analysis survives leaving the page, closing the tab and a second upload.
- A list of the organization's scripts with their state, on the Script-to-Sponsors page.
- A sign on every page while a script analyzes, and a message when it finishes.
- Title, type and "Made by" filled in, visibly, and correctable in one click.
- Cast per character on the results, with prices and blocked sponsors updating.

## Non-goals

- No change to detection, pricing rules, rewrites, previews, the Vault or publishing.
- No worker process or job queue; one backend process, as today.
- No message when the app was closed while a script finished: the list shows it.
- No guessed cast: a name found in a script is only ever a suggestion.
- No clean-up of preview image files when a script is removed (slot IDs are never reused).

## Anti-goals

- A price or a blocked sponsor that changed without the user doing anything.
- A row stuck on "analyzing" forever.
- Mock or invented values shown as results.

## What was checked in the code and the data (2026-12-12)

- Leaving the page aborts the stream and the run with it; slots are saved only in the last step (`ScriptIntake.tsx`, `graphs/events.py::stream_events`, `_save_node`).
- "Made by" is display-only (it also blocks deleting the own brand). The budget feeds only the recovery bar. The type sets the base price: film €6,000, YouTube show €2,500, music video €3,000 (`config/pricing.yaml`).
- The cast drives two things: the reach factor of a character's slots, and blocked rival sponsors with proof. With no cast every factor is 1.0 and nothing is blocked (saved analysis 2: €24,000 hero, €12,000 prop).
- A script names characters, not creators. The detection already stores each slot's character (ANDA 4 slots, TUDOR 1 in "Weekend la mare"), so the character list needs no new reading.
- Model answers are cached by model, prompt, script text and schema (`call_llm`): a re-run with a new cast repeats no detection call.
- The app already runs creator indexing in the background with saved status, 2 s polling and a startup sweep.
- `productions.budget_eur` is `NOT NULL`; there is no toast component and no list endpoint.
- The roster of Global Records Group has 26 creators and no duplicates.

## Approaches

1. **Saved state and polling, like creator indexing (chosen).** The run's state is in the database, so it survives the browser and shows in a list for free; a restart leaves a clear failed state. Progress updates every 2 s instead of live.
2. **Keep the live stream, detached from the page.** Smoother progress, but the state lives in memory, a restart loses it, and the list would still need approach 1's saved state.
3. **A worker process with a queue.** Right at scale; too much for one laptop and SQLite.

Raul picked 1.

## Behaviour

**Upload.** A PDF or `.txt` up to 10 MB. A file that cannot be read is refused under the
dropzone with the reason, and no row is made. Otherwise a row appears at the top of "Your
scripts" as analyzing. Several scripts can analyze at once.

**Details read from the script.**
- Title: the first line, when it is a real line of text and not a scene heading; all capitals become sentence case ("WEEKEND LA MARE" → "Weekend la mare"). Otherwise the file name.
- Type: a screenplay (INT./EXT. headings) is a film. For an outline, the model call that already splits it into segments also says film, YouTube show or music video. It is a guess: shown at the top of the results, changed in one click, and the slots reprice.
- Made by: filled only when the organization has exactly one production company. Otherwise empty.
- Budget: never read; optional.

**States.** `analyzing` (with the current step, n of 8), `ready` (optionally with a warning
when the safety check failed for some scenes), `failed` (with the step and the reason, and
Retry). A server restart turns `analyzing` into `failed` with "The analysis stopped when the
server restarted: run it again".

**Elsewhere in the app.** A spinner next to Script-to-Sponsors in the sidebar while any script
of the organization analyzes. When a script the open app saw analyzing finishes, a message
appears at the bottom right of whatever page is open, until opened or dismissed.

**Results.** While the first analysis runs, the page shows the eight steps. After it: title,
type and maker controls, the Cast box, the budget bar, the scenes.
- Cast: one row per character of the script that has a slot; each takes one roster creator. Creators with no character can be added. Changing the cast re-runs the analysis: prices follow the creator's reach and rival sponsors of the cast's recent paid deals are blocked, with the post as evidence.
- A roster creator named in the script is suggested ("Selly is named in the script. Add to cast?") and can be added or dismissed.
- Budget: without one the bar reads "€X covered by N approved slots".

**Remove.** A script with no published, reserved or sold slot can be removed, with its slots,
after a confirmation.

## Screen copy

- Page: "Drop a script. The analysis starts on its own and keeps running while you work elsewhere."
- Under the dropzone: "Nothing else to fill in. The title, the type and who makes it are read from the script, and you can correct them on the results."
- Steps: split_scenes "Splitting the script into scenes", detect_opportunities "Finding sponsor moments", price_slots "Pricing the slots", cast_conflict_check "Checking cast conflicts", sponsor_match "Matching sponsors", generate_rewrites "Writing Before / After lines", place_internal "Placing your own assets", save_slots "Saving the slots".
- Cast, while empty: "Naming who plays a character does two things: that character's slots are priced by the creator's reach, and the creator's recent paid deals block rival sponsors, with the post as proof."
- The mockup says "Who plays her?" and "her slots"; the app cannot know that, so the build says "Choose who plays ANDA" and "slots +3.6%".

## Calls I made (Raul did not decide these; say so if one is wrong)

1. Changing the cast or the type re-runs the analysis and takes a few seconds; it is not instant.
2. After such a change, an **approved** slot whose price or sponsors changed goes back to draft for a new look. Published, reserved and sold slots are never touched. Without this, an approved slot would keep its old price and show no blocked sponsor.
3. A screenplay is taken as a film until the type is changed by hand.
4. An all-capitals title becomes sentence case, so a proper noun inside it loses its capital until renamed.
5. A suggestion can be dismissed, and stays dismissed for that script.
6. The message has no timer: it stays until opened or dismissed, at most three at once.
7. While an analysis re-runs on the results page, the review buttons and the cast and type controls are disabled.
8. The stream endpoint for the analysis goes away; "analyze" becomes "start a run". The command-line script keeps working.
9. One PR for backend and frontend, because the old form cannot work against the new API.

## Limits

- The Gemini key allows 20 requests a day per model. A script never analyzed before needs about one request per four scenes, plus one or two. A long new script can fail with "Gemini rate limit: try again in a minute"; the row shows it with Retry.
- `pnpm dev` restarts the backend when a backend file is saved; a run in progress then shows as failed.
- The message needs the app open in the browser.

## Acceptance criteria

- [ ] `POST /api/productions` with only a file answers 201, and the script is listed by `GET /api/productions` with its title, type and maker filled (test: "Weekend la mare", film, the organization's only production company).
- [ ] The analysis finishes with the page closed: after the upload request alone, `GET /api/productions/{id}` shows status `ready` and saved slots (test), and in the app the row turns ready after going to the Deal Room and back.
- [ ] "Your scripts" shows an analyzing row with its step "n of 8", a ready row that opens the results, and a failed row with the reason and a working Retry (component tests; in the app for analyzing and ready).
- [ ] While a script analyzes, the sidebar shows a spinner on every page, and when it finishes a message with "Open" appears on another page (component tests; in the app).
- [ ] An outline gets its type from the model's split answer; a type set by hand is never replaced (tests).
- [ ] Results with no budget show "€X covered by N approved slots" and "Add budget"; after adding 250000 the bar shows the percent from the backend (tests; in the app).
- [ ] Setting Theo Zeciu as ANDA and Selly as TUDOR on "Weekend la mare" reprices the slots and lists Glovo, Bolt Food and Uber Eats as blocked on the food delivery slot, each with Evidence (in the app, on a copy of the database; rule covered by tests).
- [ ] An approved slot changed by a cast change is draft again; a published slot is unchanged (tests).
- [ ] A roster creator named in the script is suggested and is in the cast only after "Add" (tests).
- [ ] Changing the type from film to YouTube show reprices a hero slot to `slot_price("youtube_show", "hero", views)` (test).
- [ ] Remove deletes a script and its slots, and is refused with 409 while a slot is published, reserved or sold or while it analyzes (tests; in the app on an old test upload).
- [ ] A production left `analyzing` is `failed` with the restart reason after the backend starts, and Retry runs it (test).
- [ ] A second start while a run is going is refused with 409 (test).

**Done when:** on a copy of the real database, `script_a.txt` dropped with no other input ends as a ready row after a visit to the Deal Room, and its results show the blocked sponsors once the cast is set.

## Verification

The agent writes the tests but does not run them (Raul's standing rule); CI and the review
pipeline run the suites on the PR. The agent does run `pnpm types`, and does the in-app walk
of Task 11 on a copy of the database, with screenshots in the PR. Anything not seen in the
app is reported as "covered by tests, not run by me".
