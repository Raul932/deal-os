import { io } from "next/cache";

import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import { splitSuggestions, type CatalogSuggestion } from "@/lib/setup";
import { LoadError } from "../LoadError";
import { SuggestionRow } from "./SuggestionRow";

/**
 * Catalog suggestions from `GET /api/sponsors/suggestions` (#162): the Chrome research file and
 * the model's suggestions for Radar campaign brands outside the catalog. The ones that name a
 * Radar campaign show first; the rest stay behind a disclosure. Nothing shows when none wait.
 */
export async function SponsorSuggestions() {
  await io();
  let suggestions: CatalogSuggestion[];
  let categories: string[];
  try {
    [suggestions, categories] = await Promise.all([
      unwrap(serverApi.GET("/api/sponsors/suggestions")),
      unwrap(serverApi.GET("/api/categories")),
    ]);
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  if (suggestions.length === 0) return null;
  const { linked, rest } = splitSuggestions(suggestions);
  const list = (rows: CatalogSuggestion[]) => (
    <ul className="divide-y divide-border rounded-xl border border-border">
      {rows.map((s) => (
        <SuggestionRow key={s.id} suggestion={s} categories={categories} />
      ))}
    </ul>
  );
  return (
    <section className="flex flex-col gap-4">
      <h2 className="flex items-baseline gap-2 text-lg font-semibold">
        Suggested sponsors{" "}
        <span className="text-base font-normal text-muted-foreground tabular-nums">{suggestions.length}</span>
      </h2>
      <p className="text-sm text-muted-foreground">
        Brands with competitors from research. Approve one to add it to the catalog: the next Radar scan shows its
        competitor cards.
      </p>
      {linked.length > 0 ? list(linked) : null}
      {rest.length > 0 ? (
        <details>
          <summary className="inline-flex min-h-11 cursor-pointer items-center rounded-lg px-2 text-sm font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
            {linked.length > 0 ? `Show ${rest.length} more` : `Show ${rest.length} suggestions`}
          </summary>
          <div className="mt-3">{list(rest)}</div>
        </details>
      ) : null}
    </section>
  );
}
