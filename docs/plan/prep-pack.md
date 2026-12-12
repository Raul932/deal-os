# Two-Sided Deal OS — Prep pack

Converted from "Two-Sided Deal OS — Prep pack.pdf" (Dec 12, 2026, Raul). The PDF is the original.

## Summary

Everything that can be prepared without code is ready. Five things still need a person before the 10:00 start, and the demo story (item 1) matters most.

### Ready in this doc and the attached files

- Tech research and model choice, with the changes they force on the plan (below).
- Sponsor catalog with 68 brands in 16 categories, ecosystem partners marked (`brands.csv`).
- A proposed roster of 27 creators and artists from Global Records and Selly Media Network (`creators.csv`, handles still empty).
- 30 Romanian disclosure terms, strong and weak, text and spoken (`disclosure_terms.csv`).
- Demo Script A (film) and Script B (YouTube show), five test briefs and ten prompt drafts.

### Before 10:00, in this order

- [ ] **Demo story (30 min):** on TikTok and Instagram, find one roster creator with a real recent paid post (for the Hard Block and the cast conflict) and the creator posts of Wolt's #adorpeWolt campaign (for the Radar). Save URLs and the exact second.
- [ ] **Handles (30 min):** fill YouTube, TikTok and Instagram handles in `creators.csv`; copy each YouTube channel ID from the channel page.
- [ ] **Organisers:** send the questions below, above all whether pre-collected public data may be imported.
- [ ] **Keys:** YouTube Data API key, Gemini billing on, Apify credits, OAuth consent screen in testing mode.
- [ ] **Assets:** export Script A and Script B to PDF; test the contact-sheet and scene-opportunity prompts once in Google AI Studio.

### What the research changes in the plan

1. Run ingestion from the laptops, never from a cloud server: YouTube blocks the transcript library from cloud IPs.
2. Use TikTok's own paid-partnership flag (`isSponsored`) as a Layer 1 paid signal.
3. Use Wolt, not Tazz, everywhere: Tazz was absorbed in 2025.
4. Flag ecosystem partners (eMAG, Lidl, KFC, Coca-Cola and others) in the Radar before pitching their competitors.
5. Connect artists via OAuth during the event: test-mode authorizations expire after 7 days.
6. The YouTube quota resets at 10:00 Romanian time, exactly when the build starts.

## Questions for the organisers

Ask these before the event; the first answer alone can save most of Phase 1.

1. May we bring public data collected before the event with third-party tools and no code of our own (for example Apify dataset exports, YouTube Studio or TikTok analytics exports)?
2. May we bring hand-written JSON fixtures and screen mockups as part of the plan?
3. At what time does the 24-hour build end, and when is the final presentation?
4. How long is the first-draft slot between 20:00 and 22:00, and do both team members need to be present?
5. Is there wired internet or a fallback network at the venue? Are any APIs or domains blocked?
6. Can artists from Global Records connect their accounts live during the demo (OAuth), or should we rely on their exported analytics?

## Roster: the organiser's ecosystem

The hackathon is run by Global Records Group, and every entity in the two modules is one of its partners. The roster below comes from public sources; handles and channel IDs are still to be filled in `creators.csv`, and WBT's creator list is not public.

### Who is who

- **Organiser:** Global Records Group. Partners on the site: Global Records, NIBIRU, Beach, Please!, Selly Media Network, Vidra Productions, WBT, Honua Music Group and The Drop. The event runs 12–13 December 2026 at HALO Events in Bucharest; "Brand Partnerships" is one of five challenges, prizes total €15,000, and the jury has 14 people (hackstage.ai).
- **WBT** stands for We Believe in Talents; its General Manager also leads commercial strategy and partnerships for Beach, Please! and NIBIRU (LinkedIn). Ask WBT for its creator list on site.
- **The Drop** is Global Records' special-projects division that connects its talents with brands (Business Review). This is the team your product serves.
- **Vidra Productions** produced *Buzz House: The Movie* (2024) with Matei Dima and Ștefan Lucian as producers; the cast included Selly, Iorga and Erika Isac (Cineuropa).
- **Selly Media Network** produces *Fugiți de acasă* (season 3 on VOYO from November 2026); its Selly and Selly Show channels total 4.4 million YouTube subscribers (Revista Biz).
- **Honua Music Group** is Global Records' US division, created after it acquired the publisher Honua Music (Romania Insider).

### Proposed roster (27)

| Name | Entity | Why in the roster |
| --- | --- | --- |
| INNA | Global Records | Label's first and biggest artist |
| Antonia | Global Records | Top artist |
| Carla's Dreams | Global Records | Top artist |
| The Motans | Global Records | Top artist |
| Irina Rimes | Global Records | Top artist |
| Minelli | Global Records | Top artist |
| Alina Eremia | Global Records | Top artist; also an influencer voice at RAC's ethics conference |
| Holy Molly | Global Records | Top artist |
| Andrei Bănuță | Global Records | Roster artist |
| Erika Isac | Global Records | Artist **and** Buzz House movie cast: ideal for the cast-conflict demo |
| Nicole Cherry | Global Records | Roster artist |
| Killa Fonic | Global Records | Roster artist; Beach, Please! 2026 line-up |
| Gran Error | Global Records | Producer duo |
| DJ Project | Global Records | Roster artist |
| Sickotoy | Global Records | Producer |
| Majii | Global Records | Roster artist |
| Vescan | Global Records | Roster artist |
| Selly | Selly Media Network | Founder; ~3.95M YouTube subscribers on @selly (vidIQ) |
| Selly Show | Selly Media Network | Secondary channel, ~567K followers (CreatorDB) |
| Iorga | Selly Media Network | Buzz House movie cast; Beach, Please! 2026 line-up |
| Costi Max | Selly Media Network | Buzz House contestant and movie cast |
| Adrian Elicopter de Luptă | Selly Media Network | Buzz House movie cast |
| Theo Zeciu | Selly Media Network | Buzz House 2 cast |
| Albert NBN | Selly Media Network | Buzz House 2 cast; Beach, Please! 2026 line-up |
| Iulia SCS | Selly Media Network | Buzz House cast |
| Vlad Neamțu | Selly Media Network | Buzz House season 3 winner |
| Cezara Cristescu | Selly Media Network | Buzz House movie cast |

Sources for the artist and cast lists: Global Records artists page, Film New Europe, Playtech, Zile și Nopți line-up, Financial Intelligence, Shapes.

**Watchlist:** pick 30–50 large Romanian creators outside these three companies on the morning of the event; it only needs handles.

## Sponsor catalog and competitor graph

The catalog has 16 categories; brands in the same row are direct competitors and share one cooldown. The full list is in `brands.csv`. Competitor sets come from general market knowledge: check any you are unsure of before the event.

| Category | Brands (mutual competitors) | Cooldown | Restriction |
| --- | --- | --- | --- |
| Telecom | Orange, Vodafone, Digi | 60 days | — |
| Banking and fintech | Banca Transilvania, BCR, ING, Raiffeisen, BRD, Revolut, Salt Bank | 60 days | 18+ for credit products |
| E-commerce and electronics | eMAG, Altex, Flanco, Temu | 60 days | — |
| Grocery retail | Lidl, Kaufland, Carrefour, Mega Image, Auchan, Penny, Profi | 60 days | — |
| Food delivery | Glovo, Bolt Food, Wolt, Uber Eats | 60 days | — |
| Quick-service restaurants | KFC, McDonald's, Burger King, Taco Bell | 60 days | — |
| Soft drinks | Coca-Cola, Pepsi | 60 days | — |
| Energy drinks | Red Bull, Monster, Hell | 60 days | Not for audiences mostly under 16 |
| Beer | Ursus, Timișoreana, Heineken, Ciuc, Bergenbier, Tuborg | 90 days | 18+ only; never in unsafe scenes |
| Betting | Superbet, Betano, Fortuna | 90 days | 18+ only; the typical brief exclusion |
| Ride-hailing | Bolt, Uber | 60 days | — |
| Cars | Dacia, Renault, Hyundai, Toyota, BMW, Mercedes-Benz | 60 days | Never with drinking or reckless driving |
| Coffee | 5 to go, Starbucks, Tucano Coffee, Ted's Coffee | 30 days | — |
| Tickets | iaBilet, Eventim | 30 days | — |
| Smartphones | Samsung, Apple, Xiaomi, Motorola | 60 days | — |
| Beauty | Nivea, L'Oréal, Gerovital, Notino, Sephora | 30 days | — |

### Market facts that change the catalog

- Tazz no longer exists as a brand: Wolt fully absorbed it in March 2025 (Antena 3). Use Wolt, not Tazz, in scripts and pitches.
- Uber announced that Uber Eats will relaunch in Romania during 2026 (CB Insights), so it is a fourth food-delivery competitor.

### Ecosystem partners ("Prior partner" data for the Vault and affinity scores)

| Brand | Relationship | Source |
| --- | --- | --- |
| eMAG | Strategic partnership with NIBIRU and Beach, Please! announced May 2026; Genius members got a dedicated "Genius Fast Lane by eMAG" festival gate | Zile și Nopți |
| Lidl | Third consecutive year at Beach, Please!, with a 1,024 m² seasonal store in Costinești open 8 July–30 August 2026 | Wall-Street.ro |
| KFC, Taco Bell (Sphera Franchise Group) | Strategic partnership to open restaurants inside NIBIRU from July 2026 | Forbes România |
| Coca-Cola | 2026 consumer promotion with Beach, Please! and NIBIRU invitations as prizes | Coca-Cola winners list |
| Coca-Cola Romania, BMW Romania, Moxy Bucharest Old Town, 5togo, Meze Audio, iaBilet | Named as NIBIRU supporting entities by a NIBIRU team member | LinkedIn post |
| VALIZA.RO | Selly's own travel platform, launched with a Beach, Please! accommodation discount: an internal ecosystem slot | Stirile ProTV |

## Ad disclosure rules and terms in Romania

Romanian creators mark ads inconsistently, so caption tags alone miss many paid posts. This is why the ledger combines the platform flag, caption terms and spoken mentions, and it is a strong argument for the product on stage.

### What the regulator found

- ANPC checked 10 Romanian influencers; all of them published commercial content, and in several cases sponsored posts and paid collaborations were not marked consistently or visibly enough (Capital).
- The check ran in March–April 2026 as part of an ICPEN action; across 228 influencers checked internationally, 92% published commercial content but only about one in five marked it properly (Forbes România).
- 70% of the Romanian influencers who used AI-generated or AI-modified content did not tell their audience (same source). This supports the "Concept preview" watermark on generated placement images.
- Labels ANPC wants clearly visible include "parteneriat plătit", "publicitate", "reclamă" and "colaborare comercială"; any benefit, including free products or discounts, needs a disclosure, and brands share responsibility (Capital).
- Industry self-regulation runs through the Romanian Advertising Council (RAC), which launched the AdEthics platform for influencer marketing in September 2025 (Revista Biz).

### Disclosure terms for `brand_terms.csv`

| Signal strength | Text and hashtags | Spoken phrases (Layer 2) |
| --- | --- | --- |
| Strong: counts as paid | #publicitate, #reclamă, #reclama, #ad, #sponsorizat, #sponsored, #paidpartnership, "parteneriat plătit", "colaborare comercială", "colaborare plătită"; TikTok `isSponsored`; Instagram paid-partnership label | "acest videoclip este sponsorizat de", "în parteneriat cu", "partenerul de azi", "mulțumim [brand] pentru susținere" |
| Weak: affiliate or gifted, counts as paid only with a brand match | "cod de reducere", "codul meu", "link în bio", #gifted, "primit cadou", "în colaborare cu" | "folosiți codul", "aveți reducere", "link-ul e în descriere" |

The spoken phrases are typical wordings to seed the dictionary, not an exhaustive list; extend it with what the 10 hand-checked exposures actually say.

## Real campaigns for the demo and numbers for the pitch

The best Radar candidate found is Wolt's #adorpeWolt campaign, which used influencer collaborations; its rivals Glovo, Bolt Food and Uber Eats are all in the catalog. The individual creator posts still have to be found by hand on TikTok and Instagram: web search does not index them.

### Campaign candidates

| Campaign | What is public | Rivals to pitch | Next step |
| --- | --- | --- | --- |
| Wolt, #adorpeWolt | 360° national campaign for Wolt's first year in Romania, including TV spots and influencer collaborations, with in-app offers until 31 May (HotNews) | Glovo, Bolt Food, Uber Eats | Search TikTok and Instagram for #adorpeWolt; save every creator post URL |
| Coca-Cola, festival promotion 2026 | Consumer promotion with Beach, Please! and NIBIRU invitations as prizes (winners list) | Pepsi | Check whether roster artists posted about it: a ready cast conflict for Pepsi |
| eMAG with NIBIRU and Beach, Please! | Strategic partnership, Genius benefits at the festival (Zile și Nopți) | Altex, Flanco | Use as a **Prior partner** example, not as a pitch target (see the rule below) |

**A rule this research surfaced:** eMAG, Lidl, KFC and Coca-Cola are partners of the organiser's own festivals. The Radar should flag any opportunity whose campaign brand is an ecosystem partner, so sales does not pitch a partner's competitor without commercial approval. Add an `is_ecosystem_partner` column to `brands.csv` and show a warning on those cards.

### Numbers for the pitch

- The Romanian influencer marketing market reached €121 million in 2026, up 8% year on year, per a MOCAPP and HypeAuditor study that scanned 20.8 million posts from 324,760 Romanian influencer accounts (Revista Biz).
- Average TikTok engagement in that study was 8.4%, against 0.57% for brand accounts (Mobilissimo).
- Global Records reported about €65 million in 2025 revenue and 40 billion streams (Music Business Worldwide).
- The founder says a signed talent has a very high chance of appearing in a movie, playing the biggest festivals and working with major brands through the in-house agency (Music Business Worldwide). That is exactly the bundle your Tier 2 sells.
- Only about one in five influencers checked internationally marked ads properly (see Disclosure rules): manual brand-safety checks miss most paid posts.

## Tech research

Two findings change the plan: TikTok's own paid-partnership flag comes back from Apify, so Layer 1 gets a free, reliable paid signal; and the transcript library is blocked from cloud servers, so ingestion must run from your laptops.

| Area | Finding | What to do |
| --- | --- | --- |
| YouTube transcripts | `youtube-transcript-api` works locally but YouTube blocks most cloud-provider IPs (PyPI). Since v1.2.0 the old `get_transcript()` call raises an error; the current call is `YouTubeTranscriptApi().fetch(video_id)` (migration note). | Run all ingestion from the laptops, never from a cloud VM. Use the new `fetch()` API. Cache every transcript; Whisper only as fallback. |
| YouTube Data API quota | 10,000 units a day by default; `videos.list`, `playlistItems.list` and `commentThreads.list` cost 1 unit each; the quota resets at midnight Pacific time (quota table). Midnight Pacific is 10:00 in Romania, the exact start of the build. | Plan ~80 creators × (1 + 1 + 10 comment pages) ≈ 1,000 units: well inside quota. Avoid `search.list`; resolve channel IDs before the event. |
| TikTok via Apify | Clockworks TikTok Profile Scraper starts at $2.50 per 1,000 results (pricing); TikTok Comments Scraper costs $1.00 per 1,000 comments (actor). The Clockworks scraper returns TikTok's "Paid partnership" flag as `isSponsored`, next to `isAd` (issue thread). | Treat `isSponsored = true` as a paid signal in Layer 1. Limit comments to ~50 per video and to roster creators to keep comment costs near $15. |
| YouTube Analytics (verified audience) | Channel reports accept `ageGroup,gender` dimensions; the `ageGroup` dimension now also includes viewers YouTube estimates to be under 18 (revision history). `reports.query` now requires the `youtube.readonly` scope (reference). | Request `yt-analytics.readonly` and `youtube.readonly`. Use the under-18 share directly for the 18+ product rule. |
| OAuth in testing mode | Testing mode allows up to 100 test users, and a test user's authorization expires 7 days after consent, refresh token included (Google help). A Brand Account can authorize if a test user manages it (same page). | Connect artists during the event, not days before. Add the Google account that manages each artist's Brand Account as test user. |
| Whisper fallback | Groq `whisper-large-v3-turbo` costs $0.04 per hour of audio (model page), billed at least 10 seconds per request (Groq). | Fine for the few demo videos without captions. |
| LangGraph parallelism | Static fan-out: several edges from one node run in the same superstep. Dynamic fan-out: return `Send` objects from a conditional edge; any state key written by parallel branches needs a reducer (docs). | Inbound match/audit/vault = static fan-out. Scene batches and per-creator concepts = `Send`. Use `Annotated[list, operator.add]` for result lists. |
| Disclosure in TikTok and Instagram data | TikTok exposes `isAd` and `isSponsored`; caption tags are inconsistent in Romania (see Disclosure rules). | Combine the platform flag, caption tags and spoken mentions; any one of them makes a paid signal. |

## Model choice per pipeline step

Use Gemini 3.8 Flash for almost everything, a Pro-class model only where writing quality is judged on stage, and Nano Banana 2 for previews. Google's model page lists Gemini 3.8 Flash (`gemini-3.8-flash`) as a new stable model and points new projects to it (models page). Model names change often: re-check that page the evening before.

| Step | Model | Why |
| --- | --- | --- |
| Brief parsing, competitor expansion, scene splitting, scene opportunities, campaign summaries | `gemini-3.8-flash` | Fast, cheap, structured JSON output |
| Layer 2 audio verification, comment audience estimate | `gemini-3.8-flash` | Many small calls; latency matters more than depth |
| Layer 3 contact sheet vision | `gemini-3.8-flash` | One multimodal call per sheet |
| High-volume fallback if rate-limited | `gemini-3.5-flash-lite` | Listed as the stable Flash-Lite model |
| Scene rewrites, in-voice concepts, pitch emails | `gemini-4-argon` or Claude | Listed by Google as the flagship reasoning model; output quality is visible to the jury |
| Placement previews | `gemini-3.1-flash-image` (Nano Banana 2) | Image generation and editing with a reference image; `gemini-3-pro-image` (Nano Banana Pro) if quality matters more than speed |
| Transcript fallback | Groq `whisper-large-v3-turbo` or `gemini-3.5-transcribe` | Gemini 3.5 Transcribe is listed as stable with speaker diarization and word timestamps (models page) |

**Cost:** Google Cloud lists introductory pricing for Gemini 3.6, 3.7 and 3.8 Flash of $0.75 input and $3.75 output per million tokens through December 31, 2026 (Vertex AI pricing). The full demo build stays far below the cost of the Apify runs.

## Demo Script A: "Weekend la mare" (comedy film excerpt)

An original 7-scene comedy excerpt in Romanian, built to trigger every pipeline feature: 9 placement spots across 7 categories, one unsafe scene, one party scene for a music sync and one festival-planning scene for an internal slot. No brand is named, so the system proposes the sponsors. Export it to PDF (about 4–5 pages) for the demo.

**How to use it:** attach two roster creators to the characters ANDA and TUDOR in the app. For the cast conflict, give ANDA a creator who has a real recent paid post with a food-delivery, telecom or soft-drink brand. Production type: film; entity: Vidra Productions; budget: €250,000.

### What the pipeline should find

| Scene | Spot | Level | Category |
| --- | --- | --- | --- |
| 1 | Food delivery order that arrives wrong | Prop | Food delivery |
| 1 | Cracked phone screen | Subtle | Smartphones |
| 2 | Ride-hailing app, Anda pays by phone | Prop | Ride-hailing, Banking |
| 3 | Coffee cups on the table | Subtle | Coffee |
| 3 | Festival tickets bought on the spot | Hero | Internal: owned festival; Tickets |
| 4 | Supermarket run, energy drink debate | Prop | Grocery retail, Energy drinks |
| 5 | Drunk cousin driving | **Unsafe: no placement** | — |
| 6 | Beach party, drinks, DJ set | Prop + music sync | Soft drinks; Internal: catalog track |
| 7 | Sunrise video shot on the phone | Hero | Smartphones |

```text
WEEKEND LA MARE
Scenariu original — fragment demo

1. INT. APARTAMENT STUDENȚESC — DIMINEAȚĂ

Un apartament cu două camere, haine pe jos, un frigider gol care
bâzâie. ANDA (22) doarme pe canapea cu laptopul pe piept. TUDOR
(23) intră în boxeri, cu telefonul în mână. Ecranul e spart în
formă de pânză de păianjen.

TUDOR
Anda. Anda. E urgență națională.

ANDA
(fără să deschidă ochii)
Dacă nu arde blocul, nu e urgență.

TUDOR
Frigiderul are un muștar și o speranță.
Am comandat mic dejun din aplicație.

Sună la ușă. Tudor deschide. Un CURIER îi întinde o pungă.

CURIER
Patru porii de sushi și un tort de nuntă.

TUDOR
Eu am comandat două omlete.

CURIER
(verifică telefonul)
Atunci cineva din bloc are o dimineață foarte proastă.

Anda se ridică brusc, ia tortul.

ANDA
Nu-l da înapoi. E un semn.

2. EXT. STRADĂ ÎN FAȚA BLOCULUI — ZI

O mașină veche, vopsită în trei culori. Tudor încearcă să pornească.
Motorul tușește și moare.

TUDOR
E timidă dimineața.

ANDA
E moartă din 2019, Tudor.

Anda scoate telefonul, comandă o mașină din aplicație.

ANDA (CONT'D)
Vine în trei minute. Plătesc eu.
(apasă pe telefon, se aude confirmarea plății)
Trec în excel: Tudor îmi datorează un tort și o cursă.

3. INT. CAFENEA DE CARTIER — ZI

O cafenea mică, plină de studenți cu laptopuri. Pe masă, două
pahare de cafea la pachet. Anda desenează un plan pe un șervețel.

ANDA
Planul. Vineri plecăm la mare. Festivalul. Trei zile.

TUDOR
Cu ce bani? Am 43 de lei și un abonament la sală pe care nu-l
folosesc.

ANDA
Am vândut tortul pe un grup de cartier. 120 de lei.

TUDOR
Ești un geniu criminal.

Anda întoarce laptopul spre el: pagina de bilete a festivalului.
Un cronometru: „Reducerea expiră în 04:59”.

ANDA
Acum sau niciodată.

TUDOR
(ezită, apoi apasă)
Dacă murim de foame la mare, măcar murim la concert.

Pe ecran: „Bilete confirmate”. Se bat cu palma, vărsând cafeaua.

4. INT. SUPERMARKET — ZI

Anda împinge un cărucior. Tudor aruncă în el pachete de chips
cu o precizie de baschetbalist.

ANDA
Avem buget de război. Paste, conserve, apă.

Tudor ridică un bax de băuturi energizante.

TUDOR
Asta e apă. Cu aripi.

ANDA
Pune-l jos sau te las aici, cu promoțiile.

Tudor pune baxul jos. Ia o singură doză, o ascunde sub geacă.
O VÂNZĂTOARE îl vede și ridică o sprânceană. Tudor o pune la loc.

5. INT. MAȘINA LUI DRAGOȘ — NOAPTE

DRAGOȘ (30), vărul lui Tudor, conduce cu o mână și ține o sticlă
în cealaltă. Muzica e dată la maximum. Anda și Tudor stau în
spate, încremeniți.

DRAGOȘ
Vă duc la mare în două ore! Am făcut traseul ăsta de o mie de ori!

ANDA
(încet, către Tudor)
A băut?

TUDOR
E Dragoș. A băut și la botezul lui.

Anda se apleacă în față, oprește muzica.

ANDA
Dragoș, trage pe dreapta. Acum.

Mașina oprește într-o benzinărie. Anda ia cheile din contact.

ANDA (CONT'D)
Tu dormi pe bancheta din spate. Noi chemăm o mașină.

DRAGOȘ
(ofensat)
Sunt cel mai bun șofer din familie!

TUDOR
Ești singurul șofer din familie.

6. EXT. PLAJĂ — FESTIVAL — NOAPTE

Mii de oameni, lumini, un DJ pe scenă. Anda și Tudor dansează în
mulțime, fiecare cu un pahar de răcoritoare în mână. Basul face
nisipul să vibreze.

TUDOR
(strigând)
Asta e piesa! Asta e piesa noastră!

ANDA
(strigând)
Tu spui asta la fiecare piesă!

TUDOR
Și am dreptate de fiecare dată!

Refrenul explodează. Toată mulțimea săre. Anda râde, își varsă
băutura pe Tudor. Lui nu-i pasă.

7. EXT. PLAJĂ — RĂSĂRIT

Plaja e aproape goală. Anda și Tudor stau pe nisip, obosiți,
fericiți. Soarele iese din mare.

TUDOR
Filmează. Trebuie să rămână dovada.

Anda ridică telefonul. Pe ecran, răsăritul arată incredibil,
chiar și cu puțină lumină.

ANDA
Cum filmează așa de bine pe întuneric?

TUDOR
(se uită la propriul telefon, cu ecranul spart)
Nu știu. Al meu filmează doar regrete.

Anda oprește filmarea. Tudor își lasă capul pe umărul ei.

TUDOR (CONT'D)
Anul viitor venim cu mașina mea.

ANDA
Anul viitor venim cu trenul.

FADE OUT.
```

## Demo Script B: "100 de lei, 24 de ore" (YouTube show outline)

An original episode outline for a challenge show, in the segment format a YouTube producer would write. It tests the outline path (LLM scene splitting instead of INT./EXT. headings) and gives a second production for the Vault. Production type: YouTube show; entity: Selly Media Network; budget: €25,000; attach 2–3 roster creators as the hosts and contestants.

```text
100 DE LEI, 24 DE ORE — Episodul 4: „Drumul spre festival”
Outline de episod — durată estimată 28 de minute

FORMAT: Trei creatori pleacă din București cu câte 100 de lei fiecare.
Cine ajunge primul la mare, cu dovadă video, câștigă un bilet VIP la
festival. Nu au voie să folosească banii proprii.

SEGMENT 1 — INTRO (00:00–02:30)
Gazda prezintă regulile în fața blocului. Fiecare concurent primește
un plic cu 100 de lei și un telefon de rezervă „de urgență”. Glume
pe tema telefoanelor vechi primite. Montaj rapid pe muzică.

SEGMENT 2 — PRIMA DECIZIE (02:30–06:00)
Un concurent cheltuie jumătate din bani pe o cursă prin aplicație
până la Gara de Nord. Al doilea încearcă autostopul. Al treilea
comandă mâncare în aplicație „ca să gândească mai bine pe stomacul
plin” și rămâne cu 31 de lei.

SEGMENT 3 — PROBA DE BANI (06:00–12:00)
Gazda le dă o șansă să câștige bani: în 20 de minute trebuie să
vândă ceva într-un supermarket ca „promoteri” improvizați. Haos la
raft, un concurent încearcă să vândă o băutură energizantă unor
adolescenți și e oprit de gazdă (moment de regulă: doar adulți).
Plățile se fac de pe telefon, cu aplicația băncii.

SEGMENT 4 — DRUMUL (12:00–18:00)
Tren, autostop, o mașină închiriată la comun cu niște străini.
Un concurent își rezervă cazarea la mare pe o platformă de turism,
cu reducere pentru festivalieri. Momente de confesional în mașină.

SEGMENT 5 — TWIST (18:00–23:00)
Gazda anunță la telefon că primul care postează un video de 15
secunde cu răsăritul la mare primește 50 de lei bonus. Concurenții
filmează cu telefoanele de rezervă; unul dintre ele filmează surprinzător
de bine noaptea.

SEGMENT 6 — FINALUL (23:00–28:00)
Sosirea la festival, verificarea dovezilor video, câștigătorul primește
biletul VIP. Montaj final pe o piesă de vară, cu cadre din tot
episodul. Call-to-action pentru episodul următor.
```

**Expected spots:** ride-hailing and food delivery (Prop, segment 2), grocery retail (Hero, segment 3), banking (Prop, segment 3), energy drinks with a correct age-safety flag (segment 3), travel platform (internal slot, segment 4), smartphones (Hero, segments 1 and 5), music sync for both montages and the owned festival as the prize (internal, segments 1 and 6).

## Five test briefs

Five fictional briefs, each built to exercise one path of the pipeline; three are in Romanian and two in English so the parser is tested on both. They use real brand names only as test inputs: never present them as briefs those brands sent.

| # | Brand | Budget | Tests |
| --- | --- | --- | --- |
| 1 | Bolt Food | €50,000 | Vault loop: Script A's food-delivery and party slots must appear in Tier 2 |
| 2 | Glovo | €60,000 | Radar path: same category as the Wolt campaign; Wolt creators must be blocked |
| 3 | Pepsi | €40,000 | Hard Block: any creator with a Coca-Cola paid post inside 60 days |
| 4 | Ursus | €70,000 | 18+ rule and unsafe-scene exclusion (Script A scene 5 must never be offered) |
| 5 | Revolut | €35,000 | English brief, exclusions list, finance category |

```text
BRIEF 1 — Bolt Food (test, fictiv)
Buget: 50.000 EUR. Perioadă: ianuarie–februarie.
Obiectiv: creșterea comenzilor în rândul tinerilor 18–30 din marile
orașe. Vrem conținut amuzant, nativ, nu reclame clasice.
Public țintă: 18–30 de ani, România (București, Cluj, Iași, Timișoara).
Mesaje obligatorii: livrare rapidă; reducere la prima comandă în aplicație.
Interdicții: fără alcool, fără jocuri de noroc, fără limbaj licențios.
Formate: TikTok, Reels, integrări în show-uri YouTube.

BRIEF 2 — Glovo (test, fictiv)
Buget: 60.000 EUR. Lansăm o campanie de iarnă în următoarele 3 săptămâni.
Vrem creatori care NU au lucrat recent cu alte aplicații de livrare.
Public: 18–35, România + diaspora din Italia și Spania.
Mesaje: comenzi de la supermarket în sub 30 de minute.
Interdicții: fără alcool, fără pariuri.

BRIEF 3 — Pepsi (test, fictiv)
Buget: 40.000 EUR. Activare de vară legată de muzică și festivaluri.
Public: 16–24, România.
Obiectiv: asociere cu momente de petrecere și muzică live.
Interdicții: niciun creator care a promovat altă băutură răcoritoare
în ultimele 60 de zile; fără alcool în cadru.

BRIEF 4 — Ursus (test, fictional)
Budget: EUR 70,000. Summer campaign around friendship and the seaside.
Target: adults 21–35 only. Audience under 18 must be below 10%.
Mandatory: "Consum responsabil" end card on every piece.
Restrictions: no scenes with driving, no minors on screen, no excessive
drinking, no gambling.

BRIEF 5 — Revolut (test, fictional)
Budget: EUR 35,000. Goal: student account sign-ups before the spring
semester. Target: 18–24, university cities in Romania.
Key message: split bills and save for trips in one app.
Exclusions: no crypto content, no gambling, no get-rich-quick tone.
Formats: YouTube integrations and TikTok series.
```

## Prompt drafts for every LLM call

Ten system prompts, one per LLM call in the plan, ready to paste into `prompts/*.md`. Test each one in Google AI Studio this morning on real inputs (a brief, a contact sheet glued from screenshots, Script A) before you write any code. All share three rules: output only JSON matching the schema, never invent numbers, keep Romanian text in Romanian.

```text
### parse_brief.md (fast tier → ParsedBrief)
You extract a structured campaign brief from text written by a brand,
in Romanian or English. Return JSON only.
Fields: brand, category (one of the catalog categories given below),
budget_eur (number; convert RON at the rate given in the input, else null),
target_age_bands (from: 13-17, 18-24, 25-34, 35-44, 45+), target_countries
(ISO codes), objectives (short list), mandatory_messages (verbatim where
quoted), exclusions (short normalized tags such as alcohol, gambling,
explicit_language, crypto, driving, minors_on_screen), timeline.
If a field is not stated, return null. Never guess a budget.
Catalog categories: {categories}

### verify_audio_mention.md (fast → AudioMention[])
You receive transcript chunks (Romanian, may mix English) with start
times, and a list of brand names that matched by dictionary.
For each real mention of a brand return: brand, timestamp_sec,
quote (max 20 words, verbatim), is_sponsored (true only if the speaker
says it is paid, sponsored, a partnership, gives a discount code, or
thanks the brand for support), confidence 0-1.
Ignore homonyms (e.g. a word that is also a brand name used in its
ordinary sense). Return [] if nothing qualifies.

### contact_sheet_vision.md (fast, image → VisualDetection[])
The image is a 3x3 grid of frames from one short video. Each tile has
its timestamp burned in the top-left corner; tiles are numbered 0-8
left-to-right, top-to-bottom.
List every visible commercial brand (logo, packaging, product shape you
are sure of, on-screen text naming a brand), plus risky content (alcohol
consumption, driving while filming, gambling screens, minors with
alcohol, explicit gestures).
For each: tile_index, timestamp_text (as printed), kind (logo, product,
text, risk), brand (null for risk), description (max 12 words),
confidence 0-1. Do not guess brands from color alone.

### audience_estimate.md (fast → AudienceEstimate)
You receive up to 300 public comments on one creator's recent videos.
Estimate the audience of people who comment (not followers).
Return age_band_shares (13-17, 18-24, 25-34, 35+; sum to 1),
confidence (low, medium, high) with one-line reason, country_shares
(RO and diaspora countries you have evidence for, from language,
place names, currency, time-zone hints), language_mix (ro, en, other),
sentiment (positive, neutral, negative shares). Use slang, school
references, spelling and topics as age signals. Never profile an
individual commenter; return aggregates only.

### scene_opportunities.md (fast → SceneOpportunity[])
You receive 3-4 scenes of a Romanian script with scene numbers.
Find natural product placement spots. For each: scene_number,
source_lines (verbatim, max 4 lines), category (catalog list),
integration_level (subtle = visible in background; prop = a character
uses it; hero = it moves the plot or is named in dialogue), character,
fit_score 1-10 with fit_reason (does it keep the humour and pace?),
safety_flag (true for drunk driving, drugs, violence, minors with
alcohol, self-harm, sexual content) with safety_reason.
A scene with safety_flag true gets no placement of cars, alcohol or
energy drinks. Prefer 1-2 strong spots per scene over many weak ones.

### scene_rewrite.md (strong → SceneRewrite)
Rewrite the given lines twice to integrate {brand} ({category}):
subtle_lines: the product is present but never named or forced;
hero_lines: the product matters to the moment and may be named once.
Keep character names, line count within +2, the same humour, register
and Romanian slang. No claims about price, health or performance.
Return original_lines unchanged, subtle_lines, hero_lines.

### in_voice_concepts.md (strong → InVoiceConcept[3])
Write 3 content ideas for {creator} promoting {brand} under this brief:
{parsed_brief}. Match the creator's real voice, using these snippets
of their own words, each with an id: {snippets}.
Each concept: title, hook (first 2 seconds), format (TikTok, Reels,
YouTube integration), beats (3-5), quoted_snippet_id (the snippet that
shows the voice you matched). Respect every exclusion and include every
mandatory message. No prices or numbers.

### campaign_summary.md (fast → CampaignSummary)
You receive captions and transcript quotes from several creators' paid
posts for one brand. Summarize the campaign: angle (one sentence),
key_messages (max 3), offer if stated verbatim, else null.
Do not estimate reach or spend; those are computed elsewhere.

### pitch_email.md (strong → PitchEmail)
Write a short sales email in Romanian from {sender} to the marketing
team of {brand}. Use ONLY these facts and numbers: {facts_json}.
Structure: one-line reason now, what we propose, why these creators or
scenes, price, next step. Max 150 words. subject max 8 words.
evidence_bullets: copy the evidence lines given, do not rewrite links.
Never invent numbers, names or results.

### placement_preview.md (image model, with packshot as reference)
Cinematic film still, 16:9, natural light matching: {scene_heading}.
{scene_description}. Characters: {characters}, faces not identifiable,
no real people. Integrate the product from the reference image
{subtle: "in the background, on a table, partly out of focus" |
hero: "held by the main character, label readable, in focus"}.
Keep the product's real shape and colors from the reference image.
No text overlays.
```

## Sources

Every claim above links to its page inline; these are the primary references to keep open during the build.

- Hackstage.ai: event page
- YouTube Data API: quota costs
- YouTube Analytics API: `reports.query`
- Google Cloud: manage app audience (OAuth testing mode)
- `youtube-transcript-api` on PyPI
- Apify: Clockworks TikTok Profile Scraper pricing
- Apify: Clockworks TikTok Comments Scraper
- Gemini API: models
- Groq: `whisper-large-v3-turbo`
- LangGraph: `Send` and `Command`
- Global Records: artists
- Capital: ANPC influencer check
- Revista Biz: Romanian influencer market 2026
