# Market Radar targets: outside creators, brand pages, hashtags (#114)

Who the Claude-in-Chrome sessions check, and in which order. Draft of 2026-12-12.

**How to read the handles.** Brand handles marked ✅ come from `backend/seed/brand_terms.csv`
(already confirmed). Creator handles are best guesses and are **all unconfirmed**: the Chrome
session opens each one, checks that it is the right person (name, blue tick, follower count)
and fixes the handle before it collects anything. A wrong handle is skipped, never guessed
again.

**Excluded:** our roster in `backend/seed/creators.csv` (Global Records and Selly Media
Network). If an account below turns out to be one of ours, skip it.

## 1. Outside creators

Priority A = check every day (stories). B = check every 2–3 days. C = discovery only (weekly).
Chosen because they promote often, and for brands in our catalog (telecom, banking,
retail, delivery, QSR, drinks, beauty, betting, cars).

### Lifestyle, family, TV faces (Instagram first)

| Pri | Name | Instagram (unconfirmed) | Why |
|---|---|---|---|
| A | Andra Gogan | `andragogan` (HypeAuditor lists it) | The CEO's example: many brands a week |
| A | Gina Pistol | `ginapistol` | Retail, beauty, family brands |
| A | Bianca Drăgușanu | `biancadragusanu` | Beauty, fashion, many story ads |
| A | Ramona Olaru | `ramonaolaru` | Beauty, lifestyle, stories |
| A | Alina Ceușan | `alinaceusan` | Beauty, family, retail |
| A | Andreea Bălan | `andreeabalanofficial` | Family, retail, beauty |
| A | Mihaela Rădulescu | `mihaela.radulescu` | Premium beauty, cars, fashion |
| A | Adela Popescu | `adelapopescu` | Family, retail, food |
| A | Gabriela Cristea | `gabrielacristea` | Family, retail |
| B | Andreea Esca | `andreeaesca` | Banking, premium brands |
| B | Andreea Raicu | `andreearaicu` | Wellness, beauty |
| B | Lavinia Pîrva | `laviniapirva` | Fashion, beauty |
| B | Ana Morodan | `anamorodan` | Fashion, beauty, events |
| B | Anisia Gafton | `anisiagafton` | Family, retail |
| B | Dani Oțil | `daniotil` | Telecom, cars, food |
| B | Dorian Popa | `dorianpopa` | Fashion, fitness, cars |
| B | Iuliana Beregoi | `iulianaberegoi` | Young audience, beauty, fashion |

### Music outside our labels (their deals are market information)

| Pri | Name | Instagram (unconfirmed) | Why |
|---|---|---|---|
| A | Smiley | `smileyofficial` | Telecom, banking, QSR campaigns |
| A | Delia | `deliamatache` | Beauty, telecom, retail |
| A | Alexandra Stan | `alexandrastan` | Beauty, fashion |
| A | Theo Rose | `theorose` | Young audience, beauty, food |
| B | Lidia Buble | `lidiabuble` | Beauty, fashion |
| B | Elena Gheorghe | `elenagheorghe` | Family, retail |
| B | Mira | to find | Beauty, drinks |
| B | Andra (singer) | `andra` (HypeAuditor lists it) | Family, retail, TV |

### Comedy, YouTube, podcasts (YouTube + Instagram)

| Pri | Name | Handle (unconfirmed) | Why |
|---|---|---|---|
| A | Mircea Bravo | YT/IG `mirceabravo` | Telecom, delivery, QSR integrations |
| A | Micutzu | IG `micutzu` | Betting, drinks, delivery |
| B | Mihai Bendeac | IG `mihaibendeac` | Telecom, banking |
| B | Mihai Morar | IG `mihaimorar` | Radio + podcast, banking, cars |
| B | Cabral | IG `cabral` | Podcast, family brands |
| B | Teo, Vio și Costel | IG individually | Betting, drinks |
| B | Bogdan Ciudoiu | YT/IG to find | Gaming: energy drinks, tech, telecom |

### Food and chefs

| Pri | Name | Handle (unconfirmed) | Why |
|---|---|---|---|
| A | JamilaCuisine | YT/IG `jamilacuisine` | Retail, packaged food, appliances (Tefal, Lidl, Kaufland) |
| B | Florin Dumitrescu | IG `chefflorindumitrescu` | Retail, appliances |
| B | Cătălin Scărlătescu | IG `catalinscarlatescu` | Retail, drinks |
| B | Sorin Bontea | IG `sorinbontea` | Retail, packaged food |

### Sport

| Pri | Name | Instagram (unconfirmed) | Why |
|---|---|---|---|
| B | Simona Halep | `simonahalep` | Banking, cars, telecom |
| B | David Popovici | `davidpopovici` | Banking, telecom, drinks |

### TikTok first (Priority C until confirmed)

| Name | TikTok (unconfirmed) | Why |
|---|---|---|
| Lucian Lazanu | to find | HypeAuditor's top Romanian TikTok creator |
| Andra Gogan | `andragogan` | Same person, TikTok stories |
| Iuliana Beregoi | `iulianaberegoi` | Young audience |
| Top 20 of the rankings below | to find | Checked weekly, added to A/B if they post paid content |

To fill the TikTok list and find more creators, use the public rankings: Favikon top TikTokers
Romania, Heepsy Romania (monthly by followers), HypeAuditor top TikTok Romania, Modash
Romania. Only creators with **Romanian audience** and **paid posts** go into A or B.

## 2. Brand pages (discovery: who promoted them)

On Instagram open each brand's **Tagged** tab and its collab posts from the last 14 days; on
TikTok search the brand name and open the newest videos that mention it. Every paid post by a
creator outside our roster goes into `data/imports/chrome/discovery/*.json` (#92 format).

Ranked by how often they pay creators in Romania:

| Pri | Category | Brands and accounts (✅ confirmed) |
|---|---|---|
| A | Delivery | Glovo `glovoromania` ✅, Wolt `adorpewolt` ✅, Bolt `boltromania` ✅ (also Bolt Food), Uber Eats |
| A | Grocery retail | Lidl `lidlromania` ✅, Kaufland `kauflandromania` ✅, Carrefour `carrefourromania` ✅, Penny `pennyromania` ✅, Profi `profi.romania` ✅, Auchan `auchanromania` ✅, Mega Image |
| A | eCommerce | eMAG `emagromania` ✅ / `emag.ro` ✅, Temu, Altex, Flanco |
| A | Telecom | Orange `orangeromania` ✅, Vodafone `vodafoneromania` ✅, Digi `digiromania` ✅ |
| A | Banking | Banca Transilvania `banca_transilvania` ✅, BCR `bcr.romania` ✅, ING `ingromania` ✅, BRD `brd_groupesocietegenerale` ✅, Revolut, Salt Bank, Raiffeisen, XTB `xtb.com` ✅ |
| A | QSR | McDonald's `mcdonaldsromania` ✅, KFC `kfcromania` ✅, Spartan `spartanrestaurant` ✅, Burger King, Taco Bell, Happy Restaurants `happyrestaurants` ✅ |
| A | Soft and energy drinks | Coca-Cola `cocacolaromania` ✅, Pepsi `pepsiromania` ✅, Hell `hellenergy` ✅, Monster `monsterenergy` ✅, Red Bull, Ape Cooler `ape.cooler` ✅, VIWA, Burn |
| A | Beauty | Notino, Sephora, L'Oreal, Nivea, Gerovital, Garnier, MAC `maccosmetics` ✅, NYX `nyxcosmetics` ✅, Maybelline, Oriflame, Bile Negre `bilenegre` ✅ |
| B | Betting (18+, flag it) | Superbet, Betano, Fortuna |
| B | Beer (18+, flag it) | Tuborg `tuborgsound` ✅, Ursus, Timișoreana, Heineken, Ciuc, Bergenbier |
| B | Cars | Dacia, BYD `bydauto` ✅, Hyundai, Toyota, Renault, carVertical |
| B | Smartphones | Samsung, Apple, Xiaomi, Motorola, Mobilfox |
| B | Coffee | 5 to go, Tucano `tucanocoffee` ✅, Ted's `tedscoffee` ✅, Starbucks |
| B | Snacks, food | Lay's `lays_romania` ✅, Milka, Snickers, Hochland |
| B | Fashion | Nike `nikeromania` ✅, Footshop, Takko, GymGlamour `gymglamour` ✅ |
| C | Other | iaBilet, Eventim, Tefal, DAAR, Meze Audio, Moxy |

Brand accounts without ✅: the Chrome session finds the official Romanian account (blue tick,
Romanian posts) and adds it to the contact row's `handles`.

## 3. Hashtags and search terms

Mainly for **TikTok** (search sorted by date). On Instagram hashtag pages show only top posts,
so they are a weak second source there.

**Disclosure** (from `backend/seed/disclosure_terms.csv`):
`#reclama`, `#reclamă`, `#publicitate`, `#sponsorizat`, `#ad`, `#paidpartnership`,
`#colaborareplatita`, `"colaborare plătită"`, `"parteneriat plătit"`,
`"în parteneriat cu"`, `"cod de reducere"`, `"codul meu"`, `#gifted`.

**Combined with a brand** (the most useful on TikTok): `<brand> reclama`, `<brand> cod`,
`#<brand>romania`, e.g. `glovo cod`, `lidl reclama`, `#emagromania`, `#kauflandromania`.

**Seasonal now (December):** `#blackfriday` (late tails), `#craciun` + brand, `#cadou` +
brand, `#giveaway` / `#concurs` (giveaways are almost always paid or gifted).

## 4. Order for the Chrome sessions

1. **Session A (Instagram):** every day, the A creators' stories (only when there is a story
   ring), then their posts from the last 7 days; then the B creators. Weekly: brand Tagged
   tabs, Priority A first.
2. **Session B (TikTok + YouTube):** TikTok searches from section 3 sorted by date, then the
   TikTok A/B creators, then the YouTube channels in section 1 (the "Includes paid
   promotion" label).
3. **Session C (contacts):** each brand found in 1–2, plus its competitors from
   `backend/seed/brands.csv`.

A creator who shows no paid content in 2 weeks drops one level. A creator found through
brand pages or hashtags with 2 or more paid posts moves up to B.
