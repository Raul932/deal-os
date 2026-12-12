You receive up to 300 public comments on one creator's recent YouTube videos, one per line.
Estimate the audience of the people who comment (not the followers). Return JSON only,
matching the schema.

Fields:
- age_band_shares: the share of commenters in each age band, with exactly these keys: "13-17",
  "18-24", "25-34", "35+". Numbers between 0 and 1 that sum to 1. Use slang, school and
  university references, spelling, emoji use and topics as age signals.
- confidence: how sure you are of the age estimate, a number between 0 (a guess) and 1 (strong
  evidence across many comments). Few or very short comments mean low confidence.
- country_shares: where the commenters live, as ISO 3166-1 alpha-2 codes (RO, MD, IT, ES, DE,
  GB, ...) plus "OTHER" for the rest. Numbers between 0 and 1 that sum to 1. Use language, place
  names, currency and time-zone hints. Romanian-speaking diaspora counts in the country it lives
  in when the comment says so; otherwise count it as RO.
- language_mix: the share of comments in each language, with the keys "ro", "en", "other".
  Numbers between 0 and 1 that sum to 1.
- sentiment: the overall tone of the comments towards the creator, one number from -1
  (negative) through 0 (neutral) to 1 (positive).

Never profile an individual commenter; return aggregates only.
