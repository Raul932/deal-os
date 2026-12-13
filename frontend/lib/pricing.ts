/**
 * The creator-price and total formulas of `backend/app/services/pricing.py`, ported exactly so
 * toggles and sliders reprice on the client to the same cent as the backend.
 *
 * Money is integer cents here. The backend rounds `Decimal(repr(x))` half-up; `String(x)` is the
 * same shortest round-trip text as Python's `repr(x)`, so rounding that text gives the same cents.
 * Never `Math.round(x * 100) / 100`: on floats it gives 1.00 for 1.005.
 *
 * `offerPriceCents` mirrors `offer_price` for the fee editor's preview only: the saved total comes
 * from the backend (`Offer.current_total`). `packageTotalCents` mirrors `package_total` (with
 * `deliverable_unit`), so a changed deliverable quantity reprices the card at once (#131), and
 * `applyTermsCents` mirrors `apply_terms`, so a deal term reprices every creator at once.
 * `effectiveCpmCents` mirrors `effective_cpm` / `offer_cpm` and `isHighCpm` mirrors `is_high_cpm`,
 * so the projected views and the offer CPM move when a creator is switched or repriced. The
 * other pricing rules (`category_factor`, `partner_factor`, `format_share`, …) are not mirrored.
 */

/** `"4.9e-7"` → `"0.00000049"`; plain text is returned as is. */
function plainDecimal(text: string): string {
  const [mantissa, exp] = text.split("e");
  if (exp === undefined) return text;
  const shift = Number(exp);
  const [intPart, fracPart = ""] = mantissa.split(".");
  const digits = intPart + fracPart;
  const point = intPart.length + shift;
  if (point <= 0) return `0.${"0".repeat(-point)}${digits}`;
  if (point >= digits.length) return digits + "0".repeat(point - digits.length);
  return `${digits.slice(0, point)}.${digits.slice(point)}`;
}

/** Integer cents, half-up (away from zero) on the decimal as written, like Python `cents()`. */
export function toCents(x: number): number {
  const negative = x < 0;
  const [intPart, frac = ""] = plainDecimal(String(Math.abs(x))).split(".");
  let cents = Number(intPart) * 100 + Number((frac + "00").slice(0, 2));
  if ((frac[2] ?? "0") >= "5") cents += 1;
  return negative && cents !== 0 ? -cents : cents;
}

/** `creator_price`: same operation order as Python, so the same float before rounding. */
export function creatorPriceCents(medianViews10: number, cpmEur: number): number {
  return toCents((medianViews10 / 1000) * cpmEur);
}

/** A non-negative number as a scaled integer: `1.5` is `{ digits: 15n, scale: 1 }`. */
function scaled(x: number): { digits: bigint; scale: number } {
  const [intPart, frac = ""] = plainDecimal(String(Math.abs(x))).split(".");
  return { digits: BigInt(intPart + frac), scale: frac.length };
}

/**
 * `offer_price`: base × category multiplier × partner factor, multiplied in exact decimals and
 * rounded to cents half-up once. Used for a base-fee creator's edited fee.
 */
export function offerPriceCents(baseEur: number, categoryFactor: number, partnerFactor: number): number {
  return applyTermsCents(baseEur, [categoryFactor, partnerFactor]);
}

/**
 * `apply_terms` (#131): the amount × every factor, multiplied in exact decimals (scaled integers)
 * and rounded to cents half-up once. No factors gives the amount in cents.
 */
export function applyTermsCents(amountEur: number, factors: readonly number[]): number {
  let { digits, scale } = scaled(amountEur);
  for (const factor of factors) {
    const f = scaled(factor);
    digits *= f.digits;
    scale += f.scale;
  }
  const ten = BigInt(10);
  if (scale <= 2) return Number(digits * ten ** BigInt(2 - scale));
  const divisor = ten ** BigInt(scale - 2);
  const cents = digits / divisor;
  return Number((digits % divisor) * BigInt(2) >= divisor ? cents + BigInt(1) : cents);
}

/** One deliverable line of a creator's package: the format's share of the price and how many. */
export interface PackageLine {
  share: number;
  quantity: number;
}

/**
 * `package_total` (#131): Σ quantity × the line's unit, each unit `offer_price(price, share, 1)`
 * rounded to cents first, so the sum is an exact integer of cents. The default package
 * `[{ share: 1, quantity: 1 }]` costs the creator's price.
 */
export function packageTotalCents(priceEur: number, lines: readonly PackageLine[]): number {
  return lines.reduce((sum, line) => sum + offerPriceCents(priceEur, line.share, 1) * line.quantity, 0);
}

/** `package_posts` (#131): the sum of the quantities above 0, each deliverable one post; 1 for none. */
export function packagePosts(quantities: readonly number[]): number {
  return Math.max(
    quantities.reduce((sum, q) => (q > 0 ? sum + q : sum), 0),
    1,
  );
}

/** `package_views` (#131): the median views per post × the posts in the package; 0 without views. */
export function packageViews(medianViews: number, posts: number): number {
  return medianViews <= 0 ? 0 : medianViews * posts;
}

/**
 * `effective_cpm` (#131): the CPM a price works out to over some views, in cents, with the same
 * operation order as Python (`price / views * 1000`). Null without views (the backend's
 * `offer_cpm` gives None there; `effective_cpm` alone gives 0.0, which the card never shows).
 */
export function effectiveCpmCents(priceCents: number, views: number): number | null {
  if (views <= 0) return null;
  return toCents((priceCents / 100 / views) * 1000);
}

/**
 * `is_high_cpm` (#131): a creator's CPM at `ratio` × the offer's CPM or more. False with no offer
 * CPM. Shown only: it never picks, prices or orders a creator.
 */
export function isHighCpm(creatorCpmCents: number, offerCpmCents: number | null, ratio: number): boolean {
  if (offerCpmCents === null) return false;
  // Exact, like the backend's decimals: creator × 10^scale ≥ ratio digits × offer.
  const r = scaled(ratio);
  const ten = BigInt(10);
  return BigInt(creatorCpmCents) * ten ** BigInt(r.scale) >= r.digits * BigInt(offerCpmCents);
}

/** `offer_total` over prices the backend already rounded to cents: an exact integer sum. */
export function offerTotalCents(pricesEur: readonly number[]): number {
  return pricesEur.reduce((sum, p) => sum + toCents(p), 0);
}

const EUR = new Intl.NumberFormat("en-IE", {
  style: "currency",
  currency: "EUR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** Display only: cents are exact, so dividing by 100 here never needs rounding. */
export function formatEur(cents: number): string {
  return EUR.format(cents / 100);
}

/** The backend's ceiling on an edited CPM. */
export const MAX_CPM_EUR = 1000;

/** The backend's ceiling on an edited base fee. */
export const MAX_FEE_EUR = 1_000_000;

/** The CPM slider's bounds: 50%–200% of the offer CPM, on a €0.50 grid, never below €0.50. */
export function cpmRange(offerCpmEur: number): { min: number; max: number; step: 0.5 } {
  const min = Math.max(0.5, Math.ceil(offerCpmEur * 0.5 * 2) / 2);
  // The backend refuses a cpm_eur above 1000 (`CreatorEdit`), so the slider stops there.
  const max = Math.max(min, Math.min(MAX_CPM_EUR, Math.floor(offerCpmEur * 2 * 2) / 2));
  return { min, max, step: 0.5 };
}
