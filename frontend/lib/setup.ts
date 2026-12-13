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
export type CreatorSummary = Schemas["CreatorSummary"];
export type CreatorCreate = Schemas["CreatorCreate"];
export type ImportCounts = Schemas["ImportCounts"];
export type SetupStatus = Schemas["SetupStatus"];
export type CatalogSuggestion = Schemas["CatalogSuggestion"];
export type SuggestionApproval = Schemas["SuggestionApproval"];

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

/** Who a new creator belongs to: one of the org's own brands, the roster, or the watchlist. */
export type BelongsTo =
  | { kind: "brand"; entityId: number }
  | { kind: "roster" }
  | { kind: "watchlist" };

export interface BelongsToOption {
  value: string;
  label: string;
  belongsTo: BelongsTo;
}

export function belongsToOptions(entities: Entity[]): BelongsToOption[] {
  return [
    ...entities.map((e) => ({
      value: `brand:${e.id}`,
      label: e.name,
      belongsTo: { kind: "brand", entityId: e.id } as const,
    })),
    { value: "roster", label: "Roster, no brand", belongsTo: { kind: "roster" } },
    { value: "watchlist", label: "Market creator", belongsTo: { kind: "watchlist" } },
  ];
}

export function defaultBelongsTo(entities: Entity[]): string {
  return entities.length > 0 ? `brand:${entities[0].id}` : "roster";
}

/** The `POST /api/creators` body, or null without a name or without any handle. */
export function creatorCreateBody(
  name: string,
  belongsTo: BelongsTo,
  youtube: string,
  tiktok: string,
): CreatorCreate | null {
  const trimmed = name.trim();
  const youtubeHandle = youtube.trim();
  const tiktokHandle = tiktok.trim();
  if (!trimmed || (!youtubeHandle && !tiktokHandle)) return null;
  const owner: Pick<CreatorCreate, "is_roster" | "entity_id"> =
    belongsTo.kind === "brand"
      ? { is_roster: true, entity_id: belongsTo.entityId }
      : belongsTo.kind === "roster"
        ? { is_roster: true, entity_id: null }
        : { is_roster: false };
  return {
    name: trimmed,
    ...owner,
    ...(youtubeHandle ? { youtube_handle: youtubeHandle } : {}),
    ...(tiktokHandle ? { tiktok_handle: tiktokHandle } : {}),
  };
}

/** Still being indexed: the list keeps polling while any creator is. */
export function isActive(c: CreatorSummary): boolean {
  return c.index_status === "pending" || c.index_status === "indexing";
}

export function activeCount(rows: CreatorSummary[]): number {
  return rows.filter(isActive).length;
}

export function importSummary(c: ImportCounts): string {
  return `${c.created} added, ${c.updated} updated, ${c.skipped} skipped`;
}

export interface ChecklistStep {
  id: "brands" | "sponsors" | "creators" | "indexed";
  label: string;
  done: boolean;
  note?: string;
}

/** The Setup checklist from the org's counts and how many creators are ready. */
export function checklistSteps(status: SetupStatus, readyCount: number): ChecklistStep[] {
  const indexing = status.creators_indexing;
  return [
    { id: "brands", label: "Add your own brands", done: status.entities_count > 0 },
    { id: "sponsors", label: "Add sponsors", done: status.sponsors_count > 0 },
    { id: "creators", label: "Add creators", done: status.creators_count > 0 },
    {
      id: "indexed",
      label: "Creators indexed",
      done: readyCount > 0 && indexing === 0,
      ...(indexing > 0 ? { note: `${indexing} still indexing` } : {}),
    },
  ];
}

/** A brief needs at least one indexed creator to match against. */
export function canRunBrief(readyCount: number): boolean {
  return readyCount > 0;
}

/** A Setup sponsor row's count of the roster's paid posts; 0 means the user added it (#182).
 * null means the count was not computed: no line, never "0 paid posts". */
export function paidPostsLine(sponsor: Pick<Sponsor, "roster_paid_posts">): string {
  const n = sponsor.roster_paid_posts;
  if (n == null) return "";
  if (n === 0) return "Added by hand";
  return `${n} paid post${n === 1 ? "" : "s"}`;
}

/** Where a catalog suggestion comes from, as the Setup list says it. */
export function suggestionSourceLabel(s: CatalogSuggestion): string {
  return s.source === "chrome" ? "Chrome research" : "Model suggestion";
}

/** The suggestions that name a current Radar campaign, then the rest (the API sends them in
 * that order). */
export function splitSuggestions(list: CatalogSuggestion[]): {
  linked: CatalogSuggestion[];
  rest: CatalogSuggestion[];
} {
  return {
    linked: list.filter((s) => s.campaign_brand != null),
    rest: list.filter((s) => s.campaign_brand == null),
  };
}

/** The approval body: only what the rep changed. `null` while the brand is blank or no
 * category is chosen. */
export function approvalBody(
  s: CatalogSuggestion,
  brand: string,
  category: string,
): SuggestionApproval | null {
  const name = brand.trim();
  if (!name || !category) return null;
  return {
    ...(name !== s.brand ? { brand: name } : {}),
    ...(category !== s.category ? { category } : {}),
  };
}
