# Issue #37 + #160: pitch modal, cooldown list, one-click outreach. Design

Plan: `docs/superpowers/plans/2026-12-13-37-pitch-modal.md`.

## Intent
A rep goes from a Radar opportunity, or from a saved offer, to a pitch they can edit and copy in one click. The rep sends it by hand. Every number still comes from code (AC-10). The rep sees who the pitch is for and how to reach them, and the app remembers that the brand was contacted. Cooldowns that end soon are listed so a freed creator can be pitched to competitors.

## Decisions (Raul, 2026-12-13)
- **Builder:** Raul's agents build #37 and all of #160. Two PRs: `be/37-pitch-modal`, then `be/160-one-click-outreach` branched from it.
- **Contacted log:** per brand, in a new `brand_outreach` table. Copying from either place counts, the Radar card or the offer page. The log survives Radar rescans, because opportunities are rebuilt on every scan.
- **Channel = medium only:** `email | form | phone`, inferred from the value. `agency` stays in `kind`.
  - Ranking: verified first, then email > form > phone, then generic > agency > person, then newest.
- **PDF:** a print page, like Export PDF and Contract draft. The browser's print dialog does "Save as PDF". No new dependency.
- **Cooldowns:** a third Market Radar tab, "Cooldowns". Rows are read-only; the creator name links to their profile. No pitch from a row.

## Approaches considered
1. **Extend what exists (chosen).** The modal attaches to the existing opportunity card, offer header, `POST /api/pitches`, `ContactRow` and `RadarTabs`. A pitch stays one click from the card.
2. **A separate Outreach workspace.** It splits "write the pitch" from the card it is about, which goes against #160's "one click from the card".
3. **Store `contacted_at` on the opportunity or on the contact.** Rejected. Rescans wipe opportunities, and a brand with no stored contact could never be marked contacted.

## Behaviour

**PitchModal** (`frontend/components/PitchModal.tsx`; it holds no workspace-specific copy)
- Props: `request: PitchRequest` (`{offer_id}` or `{campaign_id, brand}`), `brand`, `warning?: string | null`, `open`, `onOpenChange`.
- On open it calls `POST /api/pitches`. While waiting it shows "Writing the pitch…". On failure it shows the API error and a "Try again" button.
- Contents:
  - **To line:** the contact value, its channel label ("Email", "Contact form" or "Phone"), and an Unverified or Verified badge. With no contact: "No contact found yet: find the brand's address before sending."
  - The partner warning when given.
  - **Subject** (input) and **Body** (textarea), both editable.
  - **Evidence:** read-only bullets, with links clickable.
- Edits live only while the modal is open. They are not saved; closing the modal discards them, and the next open fetches again (the same cached draft).
- Actions. Copy buttons say "Copied" for 2.5 s, announced in an `sr-only` status region. If the clipboard fails, they fall back to a select-all textarea.
  - **Copy email:** `subject + "\n\n" + body + "\n\n" + evidence lines` (links kept).
  - **Copy for contact form:** `body` plus each evidence line with the URL removed (` · <url>` stripped). No subject, no links. The named-person notice stays: it is a legal line.
  - **Open form:** shown only when the contact's channel is `form`. It opens the contact URL in a new tab.
  - **PDF:** stores `{brand, to, subject, body, evidence}` in `localStorage` under `pitch-print:<uuid>`, then opens `/pitch/print?key=<uuid>` in a new tab.
- No send action anywhere.

**Entry points**
- **Radar opportunity card:** "Write pitch" button (icon `Mail`) next to Build. Request: `{campaign_id: o.campaign_id, brand: o.brand}`; warning: `partnerWarning(o)`.
- **Offer page header:** "Write pitch" next to Export PDF. Request: `{offer_id}`.
- **Production:** none yet. The backend returns 422 for `production_id` until #41; the component takes a `PitchRequest`, so #41/#44 only add a button.

**Contact on the pitch:** `PitchEmail` gains `contact: BrandContact | None = None`, which is `best_contact(conn, org.id, brand)`. The route already computes it for the notice. That gives the offer page a To line too.

**Print page** (`frontend/app/pitch/print/page.tsx`, outside the console)
- Reads the payload, removes it from storage, renders one A4 page (brand, To, subject, body, evidence), then auto-prints (same pattern as `PrintButton`).
- A missing or unreadable key shows "This pitch is no longer here. Open it again from Deal OS."

**Channel (#160)**
- `brand_contacts.channel TEXT NOT NULL DEFAULT ''`, added to `ADDED_COLUMNS`.
- `contact_channel(value)`: contains `@` and no `://` → `email`; starts with `http://` or `https://` → `form`; otherwise `phone`.
- The import sets it. `init_db` backfills rows where `channel = ''`.
- `BrandContact.channel: ContactChannel` (`Literal["email","form","phone"]`).
- `best_contact` sorts by: verified first, then `_CHANNEL_ORDER = {"email":0,"form":1,"phone":2}`, then `_KIND_ORDER`, then `found_at` desc, then id.
- `ContactRow`: a form contact shows "Contact form" as a link (new tab) to the URL instead of the raw URL. Phone and email show the value. Every row shows the channel label.

**Outreach log (#160)**
- Table:
  ```sql
  brand_outreach (
    id INTEGER PRIMARY KEY,
    org_id REFERENCES organizations(id),
    brand TEXT NOT NULL,
    channel TEXT NOT NULL,
    contact_id INTEGER,
    offer_id INTEGER,
    campaign_id INTEGER,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL
  )
  ```
- `action ∈ copy_email | copy_form | open_form`. `channel` is `email` for copy_email and `form` for the other two.
- `POST /api/brand-outreach` takes `OutreachCreate {brand, action, contact_id?, offer_id?, campaign_id?}` and returns `BrandOutreach {id, brand, channel, action, created_at}`. It is org-scoped. A `contact_id`, `offer_id` or `campaign_id` of another org → 404. An empty brand → 422.
- `latest_outreach(conn, org_id, brand)` matches by `brand_key` (the same normalisation as contacts) and returns the newest row.
- `Opportunity.last_outreach: BrandOutreach | None = None` is joined in `list_opportunities` next to `contact`.
- `GET /api/brand-outreach/latest?brand=` returns `BrandOutreach | null`, for the offer page.
- The modal posts after a successful copy or open, then calls `router.refresh()`. A failed log never blocks the copy: the copy has already happened. The modal shows a small "Not logged" note.
- Display: "Contacted 2 days ago · Email" on the opportunity card (under the contact row) and in the offer header's subtitle. The wording comes from `formatContacted(iso, now)`:
  - "Contacted today" for the same local day;
  - "Contacted yesterday";
  - "Contacted N days ago" for under 30 days;
  - otherwise "Contacted on 11 Dec".

**Cooldowns tab (#37)**
- `RadarTabs` gets a third tab: `{key: "cooldowns", label: "Cooldowns", href: "/radar?tab=cooldowns"}`.
- The server component `CooldownList` calls `GET /api/radar/cooldowns`. The list comes back sorted, soonest first, and stays in that order.
- Each row: creator (link `/creators/{creator_id}`), brand, category label, "Ends 15 Dec 2026", and "in 2 days" (or "today" when `days_left == 0`).
- Empty: "No cooldown ends in the next 30 days." Load error: `LoadError`.

**Chrome contacts prompt (#160):** Session C in `docs/plan/radar-chrome-prompts.md` gets four more places to look:
- the Instagram business "Email" button;
- press and media pages;
- the agency credited in posts or the press;
- the parent company's PR or marketing contact.

It also writes `"channel"`. The rules stay: never LinkedIn, never a guessed address.

## Non-goals
- Sending anything.
- Saving pitch edits.
- A regenerate button.
- Production pitch (#41/#44).
- A pitch from a cooldown row or from an unconfirmed lead.
- Logging PDF opens.

## Anti-goals
- Any number in the pitch that is not from code. The AC-10 test still passes.
- An unverified contact shown as verified.
- A bounced or opted-out contact in the To line.
- Mock data shown as live.
- A send button.
