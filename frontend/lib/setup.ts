/**
 * Rules for the Setup workspace and the organization gate: which org the cookie selects,
 * the copy for a failed action, and the sponsor draft between suggestion and save.
 */
import { ApiError, BackendUnreachableError } from "./api";
import type { components } from "./types";

type Schemas = components["schemas"];
export type Organization = Schemas["Organization"];
export type Entity = Schemas["Entity"];
export type EntityKind = Entity["kind"];
export type Sponsor = Schemas["Sponsor"];
export type SponsorCreate = Schemas["SponsorCreate"];
export type CompetitorExpansion = Schemas["CompetitorExpansion"];

/** The org the cookie names, or null. Never falls back to another org. */
export function resolveOrg(orgs: Organization[], cookieId: string | null): Organization | null {
  if (!cookieId) return null;
  return orgs.find((o) => String(o.id) === cookieId) ?? null;
}

export const ENTITY_KINDS: readonly { value: EntityKind; label: string }[] = [
  { value: "label", label: "Label" },
  { value: "agency", label: "Agency" },
  { value: "production_company", label: "Production company" },
  { value: "event", label: "Event" },
];

function detailOf(body: unknown): string | null {
  if (typeof body === "string") return body;
  if (body && typeof body === "object" && "detail" in body) {
    const { detail } = body as { detail: unknown };
    if (typeof detail === "string") return detail;
  }
  return null;
}

/** What to tell the user when a create, save or delete fails. */
export function actionErrorMessage(error: unknown): string {
  if (error instanceof BackendUnreachableError) {
    return "Can't reach the backend. Start it with pnpm dev, then retry.";
  }
  if (error instanceof ApiError) {
    // Conflicts, validation and the LLM failures (502, 503) carry a readable `detail`.
    if ([409, 422, 502, 503].includes(error.status)) {
      const detail = detailOf(error.body);
      if (detail) return detail;
    }
    return `The backend answered with an error (${error.status}).`;
  }
  return "Something went wrong. Try again.";
}

export interface SponsorDraft {
  brand: string;
  category: string;
  competitors: string[];
  cooldownDays: number;
  adjacentCategories: string[];
  nameVariants: string[];
}

export function draftFromSuggestion(brand: string, s: CompetitorExpansion): SponsorDraft {
  return {
    brand: brand.trim(),
    category: s.category,
    competitors: [...s.competitors],
    cooldownDays: s.cooldown_days,
    adjacentCategories: [...s.adjacent_categories],
    nameVariants: [...s.name_variants],
  };
}

export function emptyDraft(brand: string): SponsorDraft {
  return {
    brand: brand.trim(),
    category: "",
    competitors: [],
    cooldownDays: 60,
    adjacentCategories: [],
    nameVariants: [],
  };
}

/** Whole days from 0 to 365, or null. */
export function parseCooldown(raw: string): number | null {
  const text = raw.trim();
  if (!/^\d+$/.test(text)) return null;
  const days = Number(text);
  return days <= 365 ? days : null;
}

/** The `POST /api/sponsors` body, or null while the brand or category is blank. */
export function draftToCreate(d: SponsorDraft): SponsorCreate | null {
  const brand = d.brand.trim();
  const category = d.category.trim();
  if (!brand || !category) return null;
  return {
    brand,
    category,
    competitors: d.competitors,
    cooldown_days: d.cooldownDays,
    adjacent_categories: d.adjacentCategories,
    name_variants: d.nameVariants,
    // The backend defaults, sent because the generated type requires them.
    budget_tier: "mid",
    is_ecosystem_partner: false,
  };
}
