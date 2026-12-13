# Vault pictures: design (issue #191)

Issue #191 is one of three built from one approved plan (#191 Vault pictures, #192 fit rubric, #193 demo seed). The design below is shared by all three.

## Context

What prompted this (Raul, 2026-12-13): Vault cards say "No preview yet", every "Why it is worth it" shows Fit 9/10, and the Vault and Script to Sponsors look empty for the demo.

What I found on `deal-os-latest-data` (the newest data on this laptop):

- **Previews work but nothing triggers them.** A preview is only made by hand in the slot panel (`POST /api/slots/{id}/preview`), per brand, and needs a product image of that brand. Only `packshots/pepsi.png` exists. A real one was made on Dec 12 (`media/previews/slot-17-pepsi-hero.png`), so the model call is fine.
- **Fit 9/10 is what Gemini returned, but it says little.** The Vault's five slots are the same two spots (food delivery, tickets) from "Weekend la mare", which is in the database six times (five test copies). Across all 30 scored slots the spread is 8, 9, 10: the prompt keeps "1-2 strong spots per scene". The score does not feed the price.
- **Data:** one script analysed (Script A). Script B is in `backend/tests/fixtures/scripts/` but never run. No music video. Own assets: two events, no tracks. No slot is Reserved.

## Design

Decisions Raul made (2026-12-13):

| Topic | Decision |
|---|---|
| Card picture | Made automatically. Reserved or sold slot: the buyer's product. Available slot: the first suggested brand. No product image: an unbranded still of the scene. No card stays empty. |
| How it is triggered | Background job started at publish, and checked whenever the Vault is read. Card shows "Making preview…" meanwhile. |
| Product images | I collect them from the web for the brands the demo slots need; Raul looks them over before they are used. |
| Fit score | A rubric in the prompt, weaker spots let through, every script analysed again. |
| New scripts | I write invented scripts; cast and artists are real roster creators. Buzz House is added as a YouTube show, in place of the invented second show. |
| How many | Six productions, two per type. |
| Test copies | Keep one "Weekend la mare", delete the other five; deals that held their slots are rebuilt on the clean copy. |
| Vault extras | A mix of slot states through real brief runs, more own assets, catalog tracks, internal placements kept. |
| Target data | "The latest data, I do not care how." Emanuel's scraped data is on his laptop and not pushed, so the seed must run on his data set. |

Approaches considered:

- *Pictures:* (1) background job at publish plus a check on every Vault read: **picked**, one place covers publish, reserve, sell and a newly added product image; (2) a hook on each event: four or more hooks in Deal Room code that open PRs are changing; (3) the browser asks for missing pictures: nothing is made unless the Vault is open, and it fails in demo mode.
- *Demo data:* (1) a seed command over the app's own API in-process: **picked**, repeatable on any data set, which is what "latest data" needs; (2) a script against a running server; (3) by hand in the app.

My calls (not Raul's words; say so if any is wrong):

- Three issues and three PRs: pictures, fit rubric, demo seed. Build order: PR 2 (rubric, from `main`) first because it is small; PR 1 (pictures) branches from PR 2's branch; PR 3 (seed) branches from PR 1's branch, since its scratch run needs both the rubric and the pictures.
- An available slot shows the first suggested brand **that has a product image**, not strictly the first; the still is used only when none has one.
- A held slot whose buyer has no product image shows the still, never another brand's product.
- Picture variant: `subtle` for a subtle slot, `hero` for prop and hero.
- A failed picture is retried no sooner than 10 minutes later. Two pictures are made at a time.
- `fit_reason` is written in English (today it is mixed Romanian and English); script lines stay Romanian.
- The seed approves and publishes every safe sponsor slot with fit 5 or more; lower ones stay drafts in the review screen.
- Tracks are priced €8,000, the price the analysis already gives a music-sync placement.
- Product images and scripts are committed under `backend/seed/demo/` (`pnpm data:push` does not carry `packshots/`).
- Own-asset kinds are only events and tracks (`OwnAssetKind`), so "more own assets" means more events and tracks. "Internal placements" are the own-event, music-sync and cameo placements the analysis finds: the seed leaves them unrejected, so they show as scene fits on the Assets tab. They are never published as slots (existing rule).

### The demo slate (for Raul's OK)

| # | Title | Type | Maker | Budget | Cast (character = roster creator) | Spots the script should offer |
|---|---|---|---|---|---|---|
| 1 | Weekend la mare | film | Vidra Productions | €250,000 | ANDA = Cezara Cristescu, TUDOR = Theo Zeciu | exists (Script A): food delivery, ride hailing, tickets, grocery, soft drinks, smartphones; scene 5 unsafe |
| 2 | Nașii de împrumut | film | Vidra Productions | €300,000 | VLAD = Selly, MARA = Iulia SCS, NELU = Costi Max | invented wedding comedy: banking, cars, jewelry, fashion, beer (18+), quick-service restaurant, telecom; one drunk-driving scene that must be flagged unsafe |
| 3 | 100 de lei, 24 de ore: Drumul spre festival | YouTube show | Selly Media Network | €40,000 | GAZDA = Selly, contestants = Iorga, Vlad Neamtu, Costi Max | exists (Script B): ride hailing, food delivery, grocery, energy drinks (minors rule), banking, smartphones |
| 4 | Buzz House: Prima noapte în casă | YouTube show | Selly Media Network | €120,000 | GAZDA = Selly; Theo Zeciu, Cezara Cristescu, Iulia SCS, Adrian Elicopter de Lupta, Albert NBN | invented episode outline under the real Buzz House name: home appliances, ecommerce, grocery, packaged food, coffee, snacks, soft drinks, beauty, telecom |
| 5 | INNA: Rooftop | music video | Global Records | €60,000 | INNA = INNA | invented song: cars, fashion, smartphones, audio, beauty, energy drinks |
| 6 | The Motans: Ultimul tren | music video | Global Records | €35,000 | THE MOTANS = The Motans | invented song: coffee, snacks, hotels, jewelry, ride hailing, telecom |

Deals the seed makes (brief → status): Glovo → Won, Lidl → Won, Pepsi → Sent, Revolut → Sent, Samsung (new brief) → Sent, Ursus → Sent, Bolt Food → Draft, Coca-Cola → Draft. Existing brief files in `backend/scripts/briefs/` are reused.

New events (invented, for Raul's OK; today's are Beach, Please! and NIBIRU): "Buzz House Live: finala cu public" €18,000, "Selly Show Live" €12,000, "Global Records Showcase" €15,000. Tracks: the eight most viewed label-artist videos the app offers as track candidates, at most two per artist.
