export type BudgetParse = { ok: true; value: number } | { ok: false; error: string };

const NEEDS_AMOUNT = "Enter a budget above €0";
const AMBIGUOUS = "Unclear number: write it like 250000 or 250.000,50";

/** Digits in groups of three after an optional first group of one to three: 1.250 / 250.000.000 */
function isGrouped(digits: string[]): boolean {
  const [first, ...rest] = digits;
  return /^\d{1,3}$/.test(first) && rest.every((group) => /^\d{3}$/.test(group));
}

/**
 * The typed budget in euros, or why it is not one (#116). Understands Romanian and European
 * input ("250.000", "250.000,50") as well as English ("250,000", "250,000.50"). A lone
 * separator followed by exactly three digits is a thousands separator ("250.000" is 250000,
 * "250,000" is 250000); otherwise it is the decimal mark ("1,5" is 1.5). Anything that could
 * be read two ways, or has more than two decimals, is refused with a message rather than
 * guessed. Spaces and "€" are ignored.
 */
export function parseBudget(text: string): BudgetParse {
  const cleaned = text.replace(/[\s  €]/g, "").replace(/eur$/i, "");
  if (cleaned === "") return { ok: false, error: NEEDS_AMOUNT };
  if (!/^[\d.,]+$/.test(cleaned)) {
    return { ok: false, error: /^-/.test(cleaned) ? NEEDS_AMOUNT : AMBIGUOUS };
  }

  let integer: string;
  let decimals = "";
  const dots = cleaned.split(".").length - 1;
  const commas = cleaned.split(",").length - 1;

  if (dots > 0 && commas > 0) {
    // Both marks: the last one is the decimal mark, the other groups thousands.
    const decimalMark = cleaned.lastIndexOf(".") > cleaned.lastIndexOf(",") ? "." : ",";
    const groupMark = decimalMark === "." ? "," : ".";
    const parts = cleaned.split(decimalMark);
    if (parts.length !== 2 || parts[1].includes(groupMark)) return { ok: false, error: AMBIGUOUS };
    const groups = parts[0].split(groupMark);
    if (!isGrouped(groups)) return { ok: false, error: AMBIGUOUS };
    integer = groups.join("");
    decimals = parts[1];
  } else if (dots + commas === 0) {
    integer = cleaned;
  } else {
    const mark = dots > 0 ? "." : ",";
    const parts = cleaned.split(mark);
    if (parts.length > 2) {
      // Repeated: only valid as thousands ("1.250.000").
      if (!isGrouped(parts)) return { ok: false, error: AMBIGUOUS };
      integer = parts.join("");
    } else if (/^\d{3}$/.test(parts[1]) && /^[1-9]\d{0,2}$/.test(parts[0])) {
      integer = parts.join(""); // "250.000" and "250,000"
    } else {
      integer = parts[0];
      decimals = parts[1];
    }
  }

  if (integer === "" || (decimals !== "" && !/^\d{1,2}$/.test(decimals))) {
    return { ok: false, error: decimals.length > 2 ? AMBIGUOUS : NEEDS_AMOUNT };
  }
  const value = Number(decimals ? `${integer}.${decimals}` : integer);
  if (!Number.isFinite(value) || value <= 0) return { ok: false, error: NEEDS_AMOUNT };
  return { ok: true, value };
}
