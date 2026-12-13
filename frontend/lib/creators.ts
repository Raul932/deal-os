import { ApiError, BackendUnreachableError } from "./api";
import { EXPOSURE_TYPE_LABEL, type Exposure } from "./exposure";
import type { components } from "./types";

export type CreatorSummary = components["schemas"]["CreatorSummary"];
export type CreatorProfile = components["schemas"]["CreatorProfile"];
export type Cooldown = components["schemas"]["Cooldown"];

/**
 * Ledger badges say what is in a creator's ledger, never a per-brand verdict: Hard Block
 * and Soft Warning need an asking brand, and the Creators workspace has none.
 */
export type LedgerTone = "hard" | "soft" | "clean" | "neutral";

export interface LedgerBadgeSpec {
  tone: LedgerTone;
  label: string;
}

const MISSING = "—";

const COMPACT = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });

export function formatViews(n: number | null | undefined): string {
  return n == null ? MISSING : COMPACT.format(n);
}

export function formatEngagement(ratio: number | null | undefined): string {
  if (ratio == null) return MISSING;
  const percent = ratio * 100;
  // Below 1%, one decimal rounds most real ratios (about 0.05%) to zero: keep 2 significant digits.
  if (percent > 0 && percent < 1) return `${Number(percent.toPrecision(2))}%`;
  return `${percent.toFixed(1)}%`;
}

export function initials(name: string): string {
  const letters = name
    .split(/\s+/)
    .map((word) => word.match(/\p{L}/u)?.[0])
    .filter((letter): letter is string => Boolean(letter))
    .slice(0, 2)
    .join("");
  return letters ? letters.toUpperCase() : "?";
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

export function cardBadges(
  c: Pick<CreatorSummary, "paid_exposures_count" | "active_cooldowns_count">,
): LedgerBadgeSpec[] {
  if (c.paid_exposures_count === 0) return [{ tone: "clean", label: "No paid posts" }];
  const badges: LedgerBadgeSpec[] = [];
  if (c.active_cooldowns_count > 0) {
    badges.push({
      tone: "hard",
      label: plural(c.active_cooldowns_count, "active cooldown", "active cooldowns"),
    });
  }
  badges.push({ tone: "neutral", label: plural(c.paid_exposures_count, "paid post", "paid posts") });
  return badges;
}

export function exposureBadge(e: Exposure, cooldowns: Cooldown[]): LedgerBadgeSpec {
  if (e.exposure_type !== "paid_ad") {
    return { tone: "soft", label: EXPOSURE_TYPE_LABEL[e.exposure_type] };
  }
  const active = cooldowns.find((c) => c.exposure_id === e.id);
  if (!active) return { tone: "neutral", label: "Paid ad · cooldown over" };
  if (active.days_left <= 0) return { tone: "hard", label: "Paid ad · cooldown ends today" };
  return {
    tone: "hard",
    label: `Paid ad · cooldown, ${plural(active.days_left, "day", "days")} left`,
  };
}

/** Newest first; ties by id, newest id first. Returns a new array. */
export function timeline(exposures: Exposure[]): Exposure[] {
  return [...exposures].sort(
    (a, b) => Date.parse(b.posted_at) - Date.parse(a.posted_at) || b.id - a.id,
  );
}

export function parseCreatorId(raw: string): number | null {
  return /^[1-9]\d*$/.test(raw) ? Number(raw) : null;
}

/** The backend's 404 for an organization id it does not know (a stale `deal_os_org` cookie). */
export function isUnknownOrgError(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 404) return false;
  const { body } = error;
  const detail =
    body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : body;
  return typeof detail === "string" && detail.startsWith("Unknown organization");
}

export function loadErrorMessage(error: unknown): string {
  if (error instanceof BackendUnreachableError) {
    return "Can't reach the backend. Start it with pnpm dev, then retry.";
  }
  if (error instanceof ApiError) {
    if (isUnknownOrgError(error)) {
      return "This organization no longer exists. Pick one in the top bar.";
    }
    if (error.status === 400) return "No organization selected.";
    return `The backend answered with an error (${error.status}).`;
  }
  return "Something went wrong loading this page.";
}
