# Document 1 · Design

## Intent

Someone who knows MOCAPP finds each of its seven public capabilities in Deal OS, and an offer
holds a short list of creators that suit the brand, each with a stated reason.

## Goals, non-goals, anti-goals

- Goals: the acceptance criteria of #131 (parts A–G) and of Part 0 below.
- Non-goals (from the issue): e-signature, chat with creators, counting clicks or sales on
  tracked links, a creator login. Also not built: followers as a measure of a creator's size;
  verified audience collection; proof results on the client link; TikTok comment sentiment;
  Instagram proof.
- Anti-goals: a euro figure computed outside `pricing.py` or its mirror; a model doing
  arithmetic; a saved offer whose total changes on load; a run's tiers rewritten by an edit;
  the funnel role or reach-for-price changing a score, a price or the order.

## Approaches

1. **Chosen: overrides on the saved run.** The run's tiers stay as built. Deliverables join the
   per-creator saved edits; terms, the landing page and the client's answer are columns on the
   offer. One price chain in `pricing.py` (creator price → deliverables → terms), mirrored in
   `frontend/lib/pricing.ts`. Roles, reach, tracking and the contract are computed when the
   offer is read.
2. Re-run the offer to reprice: loses the run's picks and the rep's edits. Dropped.
3. Price on the frontend only: breaks "every euro comes from `pricing.py`". Dropped.

## Decisions (Raul's unless marked "my call")

**Part 0 · Creator selection**
- Each creator gets a stored **content profile**: one model call at indexing over their posts
  (what they make, for whom, in what tone), shown on the creator page.
- On every run a model judges each candidate against the brief: **brand fit 1–10 and a
  one-line reason**, from the brief, the profile, the tone summary and past paid work by
  category. Code turns it into the largest part of the match score; the card shows the reason.
  Model cost is not a design input (the team has Gemini and Claude credits).
- Match weights (my call, constants): brand fit 0.35, audience 0.30, momentum 0.15, category
  affinity 0.10, tone 0.10. A part with no data is left out of both sums, as today.
- How many: the brief's **creators wanted** when it names a number (parsed, editable in the
  form): the best that many that fit the budget. Otherwise only **good fits** (match ≥ 0.60),
  best first, **at most 6**, within the budget. If nobody reaches 0.60: the top 3 with "No
  strong fit: these are the closest". Numbers live in `backend/config/pricing.yaml`.
- A creator with no audience data stays a candidate (neutral 0.5), marked "No audience data".
- Reach against price is **shown, never used to pick**: each card shows the CPM its price works
  out to, and "High price for the reach" at 3× the offer's CPM or more (built in Part F).
- Data, not code: `scripts.audience --roster` has only run for 6 of 26 creators; Raul runs it
  (and the new `scripts.content_profiles`) on the shared DB after the Part 0 PR merges.

**Part A · The client answers; contract draft**
- Buttons on the link while the deal is Draft or Sent and not archived.
- Accept: name (required), note (optional), and when the offer has Tier 2 extras a choice
  "Creators only" or "Creators and Tier 2 extras". Accept sets Won. With "Creators only" the
  deal's Vault slots are released, not sold.
- Ask for changes: note to the activity, status unchanged, link closed (shows the note, no
  buttons) until the rep saves a new version.
- A Won deal is locked: no edits, deliverables or terms until the status is set back to Sent
  or Draft, which clears the acceptance and reopens the link.
- Contract draft: a button on the deal page at every status; printable; English; blank company
  details and signature lines; "Draft, not signed"; one price per creator (my call: no
  per-deliverable prices, so the total cannot drift by a cent).
- My calls: an accept with no included creator is refused; a second answer gets 409.

**Part B · Deliverables**
- The creator's price buys 1 post in the **main format** of their main platform (YouTube
  integration, TikTok video, Instagram Reel). Every other deliverable costs a share of that
  price: dedicated YouTube video 2.0, YouTube Short 0.25, TikTok video 0.5, Reel 0.5, Story
  set 0.25.
- A creator is offered only formats of platforms they have a handle for.
- Main platform: the one most of the last 10 indexed posts are on (ties: YouTube, TikTok,
  Instagram); with no posts, the first handle in that order.
- My calls: at least one deliverable stays; at most 10 of a format; an offer saved before this
  change shows "1 × Standard package" and offers no formats.

**Part E · Deal terms**: exclusivity 3 months × 1.3, 6 months × 1.5; usage rights × 1.3; peak
season × 1.2; they multiply. Saved with Save, one activity event per changed term. Bench
prices carry the terms (my call). Slots, events and tracks are never surcharged. The client
link lists the set terms once.

**Part F · Reach**: projected views = sum of the included creators' median views; offer CPM =
creators' total over those views. On the totals bar, the deal list ("Reach" column), the client
link. Label: "A projection from each creator's median views per post (last 10 posts) times the posts in their package. Creators only."

**Part G · Funnel role**: table in `backend/config/funnel.yaml`: TikTok and Instagram creators
awareness, YouTube creators consideration; slots subtle awareness, prop consideration, hero
conversion; owned events and catalog tracks awareness. `objective_stage` on the brief (parse
sets it, the form edits it). The stage is not part of the deal-history key (my call).

**Part D · Creator filters**: search (case and diacritics ignored), platform (has a handle),
agency, roster or watchlist, price tier (micro, mid, top by median views, the existing
`creator_tier`), audience (the creator's largest band), active cooldown; sort by median views
or engagement; all in the URL. Roster and Watchlist sections stay, sorted inside each.

**Part C · Results**
- Landing page typed by the rep in the deal's Results section, saved on the deal.
- Tracked link: landing page + `utm_source=<creator>`, `utm_medium=creator`,
  `utm_campaign=<brand>-<deal id>`. Promo code: creator name, capitals, no diacritics or
  spaces, at most 10 letters, plus the deal id (`STEFANRADU42`); a clash inside a deal adds
  `-<creator id>` to each clashing code.
- Proof run on Won deals only. YouTube in full; TikTok with views, likes, comments and
  caption-only checks plus the note "No transcript or comment sentiment for TikTok"; Instagram
  refused. One request (up to a minute), report stored per deal and creator.

## Left to the builder

Component internals, test fixtures, copy not quoted here, and the exact prompts' wording.
