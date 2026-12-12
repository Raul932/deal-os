/**
 * The creator-price and total formulas of `backend/app/services/pricing.py`, ported exactly so
 * toggles and sliders reprice on the client to the same cent as the backend.
 *
 * Money is integer cents here. The backend rounds `Decimal(repr(x))` half-up; `String(x)` is the
 * same shortest round-trip text as Python's `repr(x)`, so rounding that text gives the same cents.
 * Never `Math.round(x * 100) / 100`: on floats it gives 1.00 for 1.005.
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

/** A non-negative number as exact decimal digits and their scale: 1.25 → [125n, 2]. */
function decimalParts(x: number): [bigint, number] {
  const [intPart, frac = ""] = plainDecimal(String(x)).split(".");
  return [BigInt(intPart + frac), frac.length];
}

/**
 * `offer_price`: base × category multiplier × partner factor in exact decimals, half-up once.
 * Each factor is read as written (`String(x)`, Python's `repr`), multiplied as integers and
 * rounded to cents once, so no float multiplication can shift a cent.
 */
export function offerPriceCents(baseEur: number, categoryFactor: number, partnerFactor: number): number {
  // BigInt(…) rather than `1n` literals: the tsconfig target is ES2017.
  const ten = BigInt(10);
  let digits = BigInt(1);
  let scale = 0;
  for (const factor of [baseEur, categoryFactor, partnerFactor]) {
    const [d, s] = decimalParts(factor);
    digits *= d;
    scale += s;
  }
  if (scale <= 2) return Number(digits * ten ** BigInt(2 - scale));
  const divisor = ten ** BigInt(scale - 2);
  return Number((digits + divisor / BigInt(2)) / divisor);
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

/** The CPM slider's bounds: 50%–200% of the offer CPM, on a €0.50 grid, never below €0.50. */
export function cpmRange(offerCpmEur: number): { min: number; max: number; step: 0.5 } {
  const min = Math.max(0.5, Math.ceil(offerCpmEur * 0.5 * 2) / 2);
  const max = Math.max(min, Math.floor(offerCpmEur * 2 * 2) / 2);
  return { min, max, step: 0.5 };
}

/** The fee slider's bounds: 50%–200% of the fee on a €100 grid, never below €100. */
export function feeRange(feeEur: number): { min: number; max: number; step: 100 } {
  const min = Math.max(100, Math.ceil((feeEur * 0.5) / 100) * 100);
  const max = Math.max(min, Math.floor((feeEur * 2) / 100) * 100);
  return { min, max, step: 100 };
}
