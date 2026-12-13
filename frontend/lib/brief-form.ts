/**
 * Rules of the Deal Room brief form: the parsed brief, the competitor chips and the run
 * request. No React here, so every rule is unit-tested on its own.
 *
 * `POST /api/briefs/parse` returns no competitors, so the chips come from the org's
 * catalog (`GET /api/sponsors`), matched the way the backend matches brands
 * (`find_sponsor` in `backend/app/services/orgs.py`).
 */
import { ApiError, BackendUnreachableError } from "./api";
import { isUnknownOrgError, loadErrorMessage } from "./creators";
import { FUNNEL_STAGES, type FunnelStage } from "./funnel";
import { RunError } from "./sse";
import type { components } from "./types";

export type ParsedBrief = components["schemas"]["ParsedBrief"];
export type Offer = components["schemas"]["Offer"];
export type BriefRunRequest = components["schemas"]["BriefRunRequest"];
export type Sponsor = components["schemas"]["Sponsor"];
export type AgeBand = ParsedBrief["target_age_bands"][number];

export const AGE_BANDS: readonly AgeBand[] = ["13-17", "18-24", "25-34", "35+"];

/** Where the competitor chips came from, shown under them. */
export type CompetitorSource = "catalog" | "not-in-catalog" | "catalog-unavailable";

export interface BriefForm {
  /** The brief as parsed, then edited; fields the form does not show pass through. */
  brief: ParsedBrief;
  competitors: string[];
  competitorSource: CompetitorSource;
  /** The catalog entry the brand matched, when it matched one. */
  catalogBrand: string | null;
  /** That catalog entry's cooldown in days, shown beside the competitors; null with no entry. */
  catalogCooldownDays: number | null;
  /** The user added or removed a competitor chip. */
  competitorsEdited: boolean;
  /** Set by a rerun: the brand and competitors the offer was built with, kept while the brand stays. */
  saved?: { brand: string; competitors: string[] };
}

/** Case- and diacritic-insensitive form of a name, as `fold` in `services/orgs.py`. */
export function foldName(name: string): string {
  // Python casefold(): upper-then-lower maps ß to ss and final sigma to sigma, which
  // toLowerCase() alone does not. Only nonspacing marks go, like `combining()`.
  return name.trim().normalize("NFKD").replace(/\p{Mn}/gu, "").toUpperCase().toLowerCase();
}

/** A brand name with spaces and punctuation ignored too, as `brand_key` in `services/orgs.py`. */
export function brandKey(name: string): string {
  return foldName(name).replace(/[^\p{L}\p{N}]+/gu, "");
}

/**
 * The catalog entry whose brand or a name variant matches `brand`. Failing an exact match,
 * the longest catalog name that opens `brand` at a word boundary ("Red Bull Zero" finds
 * "Red Bull").
 */
export function findSponsor(sponsors: readonly Sponsor[], brand: string): Sponsor | null {
  const wanted = foldName(brand);
  if (!wanted) return null;
  let best: { length: number; sponsor: Sponsor } | null = null;
  for (const sponsor of sponsors) {
    for (const name of [sponsor.brand, ...sponsor.name_variants]) {
      const folded = foldName(name);
      if (folded === wanted) return sponsor;
      if (folded && wanted.startsWith(`${folded} `) && (best === null || folded.length > best.length)) {
        best = { length: folded.length, sponsor };
      }
    }
  }
  return best ? best.sponsor : null;
}

function competitorsFor(
  brand: string | null | undefined,
  catalog: readonly Sponsor[] | null,
): Pick<BriefForm, "competitors" | "competitorSource" | "catalogBrand" | "catalogCooldownDays"> {
  if (catalog === null) {
    return { competitors: [], competitorSource: "catalog-unavailable", catalogBrand: null, catalogCooldownDays: null };
  }
  const match = brand ? findSponsor(catalog, brand) : null;
  if (!match) {
    return { competitors: [], competitorSource: "not-in-catalog", catalogBrand: null, catalogCooldownDays: null };
  }
  return {
    competitors: [...match.competitors],
    competitorSource: "catalog",
    catalogBrand: match.brand,
    catalogCooldownDays: match.cooldown_days,
  };
}

/**
 * The brief with the catalog's category when its brand is a catalog sponsor: the backend
 * prices a catalog brand with its catalog category whatever the brief says
 * (`graphs/inbound.py`), so the form shows that one.
 */
function withCatalogCategory(brief: ParsedBrief, catalog: readonly Sponsor[] | null): ParsedBrief {
  const match = catalog && brief.brand ? findSponsor(catalog, brief.brand) : null;
  return match ? { ...brief, category: match.category } : brief;
}

/** A fresh form from a parse; `catalog` is `null` when reading the catalog failed. */
export function formFromParse(parsed: ParsedBrief, catalog: readonly Sponsor[] | null): BriefForm {
  return {
    brief: withCatalogCategory(parsed, catalog),
    ...competitorsFor(parsed.brand, catalog),
    competitorsEdited: false,
  };
}

/** A new brand: a catalog brand brings its category; untouched competitor chips follow it. */
export function withBrand(form: BriefForm, brand: string, catalog: readonly Sponsor[] | null): BriefForm {
  const brief = withCatalogCategory({ ...form.brief, brand }, catalog);
  if (form.competitorsEdited) return { ...form, brief };
  // A rerun keeps the offer's competitors while the brand is the offer's; a new brand brings its own.
  const { saved } = form;
  if (saved && foldName(brand) === foldName(saved.brand)) {
    return {
      ...form,
      brief,
      competitors: [...saved.competitors],
      competitorSource: "catalog",
      catalogBrand: saved.brand,
      catalogCooldownDays: (catalog && findSponsor(catalog, saved.brand)?.cooldown_days) ?? null,
    };
  }
  return { ...form, brief, ...competitorsFor(brand, catalog) };
}

export function withCategory(form: BriefForm, category: string | null): BriefForm {
  return { ...form, brief: { ...form.brief, category } };
}

/**
 * An offer's brief back in the form, for "Edit brief and run again": the brand and category
 * the offer was built with, and its competitors as they were sent (no catalog lookup, no parse). The competitors count as
 * untouched: a changed brand brings its own from the catalog.
 */
export function formFromOffer(offer: Offer): BriefForm {
  return {
    brief: { ...offer.parsed_brief, brand: offer.brand, category: offer.category },
    competitors: [...offer.competitors],
    competitorSource: "catalog",
    catalogBrand: offer.brand,
    catalogCooldownDays: null,
    competitorsEdited: false,
    saved: { brand: offer.brand, competitors: [...offer.competitors] },
  };
}

/**
 * A new brief opened from a Vault slot ("Start an offer with it", #142): the brand picked there
 * and the slot's category, nothing parsed. The brand goes through `withBrand`, so a catalog
 * sponsor brings its competitors and its catalog category (the one the backend prices with);
 * any other brand keeps the slot's category.
 */
export function formFromVault(brand: string, category: string | null, catalog: readonly Sponsor[] | null): BriefForm {
  const blank: BriefForm = {
    brief: {
      brand: null,
      category,
      budget_eur: null,
      target_age_bands: [],
      target_countries: [],
      objectives: [],
      mandatory_messages: [],
      exclusions: [],
    },
    competitors: [],
    competitorSource: catalog === null ? "catalog-unavailable" : "not-in-catalog",
    catalogBrand: null,
    catalogCooldownDays: null,
    competitorsEdited: false,
  };
  return brand ? withBrand(blank, brand, catalog) : blank;
}

export function withCompetitors(form: BriefForm, competitors: string[]): BriefForm {
  return { ...form, competitors, competitorsEdited: true };
}

/** `raw` trimmed and appended, unless blank or already there (ignoring case and spaces). */
export function addChip(list: readonly string[], raw: string): string[] {
  const value = raw.trim();
  if (!value) return [...list];
  const key = foldName(value);
  if (list.some((item) => foldName(item) === key)) return [...list];
  return [...list, value];
}

export function removeChip(list: readonly string[], value: string): string[] {
  return list.filter((item) => item !== value);
}

/** The backend's limit on `creators_wanted` (`ParsedBrief` in `schemas.py`). */
export const MAX_CREATORS_WANTED = 50;

/**
 * The "Creators wanted" field as the brief's `creators_wanted` (#131): a whole number from 1,
 * capped at the backend's 50; empty, zero or not a number is null, and the run then picks
 * the best fits.
 */
export function creatorsWanted(raw: string): number | null {
  const value = Number(raw.trim());
  if (!raw.trim() || !Number.isFinite(value)) return null;
  const whole = Math.floor(value);
  return whole < 1 ? null : Math.min(whole, MAX_CREATORS_WANTED);
}

/**
 * The "Stage" select's value as the brief's `objective_stage` (#131): one of the three funnel
 * stages, or null for "Not set" (the empty value). Shown only: the run's creators, scores,
 * prices and order do not depend on it.
 */
export function objectiveStage(raw: string): FunnelStage | null {
  return FUNNEL_STAGES.find((stage) => stage === raw) ?? null;
}

/** A two-letter country code, upper-cased, or `null`. */
export function countryCode(raw: string): string | null {
  const value = raw.trim();
  return /^[A-Za-z]{2}$/.test(value) ? value.toUpperCase() : null;
}

/**
 * The shared category `category` names, matched as `_shared_category` in `api/briefs.py` does
 * (case ignored, spaces and hyphens as underscores); null for none or an unknown one.
 */
export function sharedCategory(
  category: string | null | undefined,
  categories: readonly string[],
): string | null {
  if (!category?.trim()) return null;
  const key = category.trim().toLowerCase().replace(/[ -]/g, "_");
  return categories.find((name) => name.toLowerCase() === key) ?? null;
}

/**
 * What the brief still needs before Run, as the line under the button; null when it can run.
 * With the shared `categories` loaded, a category outside them counts as none (the backend
 * would refuse it).
 */
export function missingToRun(form: BriefForm, categories?: readonly string[] | null): string | null {
  if (!form.brief.brand?.trim()) return "Add a brand to run.";
  const category = form.brief.category?.trim();
  if (!category || (categories && !sharedCategory(category, categories))) {
    return "Pick a category to run.";
  }
  return null;
}

export function canRun(form: BriefForm, categories?: readonly string[] | null): boolean {
  return missingToRun(form, categories) === null;
}

/**
 * The body of `POST /api/briefs/run`. `competitors: null` lets the backend use its catalog:
 * whenever the chips did not come from the catalog here and the user never touched them, so
 * a brand match this form misses never overrides the backend with an empty list.
 */
export function runRequest(form: BriefForm): BriefRunRequest {
  const useBackendCatalog = form.competitorSource !== "catalog" && !form.competitorsEdited;
  return { brief: form.brief, competitors: useBackendCatalog ? null : [...form.competitors] };
}

/** What to tell the user when parsing or running fails. */
export function briefErrorMessage(error: unknown): string {
  if (error instanceof RunError) return error.message;
  if (error instanceof BackendUnreachableError) return loadErrorMessage(error);
  if (error instanceof ApiError) {
    if (error.status === 400 || isUnknownOrgError(error)) return loadErrorMessage(error);
    const { body } = error;
    const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : body;
    return typeof detail === "string" && detail ? detail : loadErrorMessage(error);
  }
  return "Something went wrong.";
}

/** The backend's limit for a brief PDF (`services/pdf.MAX_PDF_BYTES`). */
export const MAX_PDF_BYTES = 10 * 1024 * 1024;

/** Why a file cannot be sent as a brief, in the backend's own words; null when it can. */
export function pdfProblem(file: { name: string; type: string; size: number }): string | null {
  if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
    return "Upload a PDF";
  }
  if (file.size > MAX_PDF_BYTES) return "The PDF is over 10 MB";
  return null;
}

/** The multipart body of `POST /api/briefs/parse`: the text when there is any, the file if given. */
export function parseBody(text: string, file: File | null): FormData {
  const body = new FormData();
  if (text.trim()) body.set("text", text);
  if (file) body.set("file", file);
  return body;
}
