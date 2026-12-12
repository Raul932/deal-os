"use client";

import { useReducer } from "react";
import Link from "next/link";
import { ChevronLeft, Radar } from "lucide-react";
import {
  initialState,
  isEdited,
  offerReducer,
  priceCents,
  splitCreators,
  totals,
  type Offer,
} from "@/lib/offer-state";
import { toCents } from "@/lib/pricing";
import { OfferCreatorCard } from "./OfferCreatorCard";
import { OfferTotals } from "./OfferTotals";

const GRID = "grid gap-4 sm:grid-cols-2 2xl:grid-cols-3";

/** The Tier 1 offer, editable on the client: toggles and CPMs reprice locally, never saved. */
export function OfferEditor({ offer }: { offer: Offer }) {
  const [state, dispatch] = useReducer(offerReducer(offer), offer, initialState);
  const { editable, blocked } = splitCreators(offer);

  return (
    <div className="flex flex-col gap-8">
      <header className="flex flex-col gap-2">
        <Link
          href="/deal-room"
          className="inline-flex min-h-11 w-fit items-center gap-1 rounded-lg pr-2 text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <ChevronLeft aria-hidden className="size-4" />
          Deal Room
        </Link>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <h1 className="text-2xl font-semibold tracking-tight">
            {offer.brand}{" "}
            <span className="font-normal text-muted-foreground">
              · {offer.category.replaceAll("_", " ")} · Offer #{offer.id}
            </span>
          </h1>
          {offer.source === "radar" && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-0.5 text-xs font-medium">
              <Radar aria-hidden className="size-3.5" />
              Radar
            </span>
          )}
        </div>
        <p className="text-sm text-muted-foreground">
          {[
            offer.competitors.length > 0 && `Competitors: ${offer.competitors.join(", ")}`,
            `cooldown ${offer.cooldown_days} days`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </header>

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
        <div className="flex min-w-0 flex-col gap-10">
          <section aria-labelledby="tier1" className="flex flex-col gap-4">
            <h2 id="tier1" className="text-lg font-semibold">
              Tier 1 · {editable.length} {editable.length === 1 ? "creator" : "creators"}
            </h2>
            {editable.length === 0 ? (
              <p className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
                No creators fit this brief
              </p>
            ) : (
              <div className={GRID}>
                {editable.map((c) => {
                  const edit = state.creators[c.creator_id];
                  if (!edit) return null;
                  const id = c.creator_id;
                  return (
                    <OfferCreatorCard
                      key={id}
                      variant="editable"
                      creator={c}
                      priceCents={priceCents(offer, state, id)}
                      edit={edit}
                      overBudgetAtRun={!c.included}
                      onToggle={() => dispatch({ type: "toggle", id })}
                      onCpmChange={(cpmEur) => dispatch({ type: "setCpm", id, cpmEur })}
                      onCpmReset={() => dispatch({ type: "resetCpm", id })}
                    />
                  );
                })}
              </div>
            )}
          </section>

          {blocked.length > 0 && (
            <section aria-labelledby="blocked" className="flex flex-col gap-4">
              <h2 id="blocked" className="text-lg font-semibold">
                Blocked and excluded · {blocked.length}
              </h2>
              <div className={GRID}>
                {blocked.map((c) => (
                  <OfferCreatorCard
                    key={c.creator_id}
                    variant="blocked"
                    creator={c}
                    priceCents={toCents(c.price_eur)}
                  />
                ))}
              </div>
            </section>
          )}
        </div>

        {/* Sticky beside the grid on wide screens, at the bottom of the viewport on narrow ones. */}
        <OfferTotals
          totals={totals(offer, state)}
          edited={isEdited(offer, state)}
          onResetAll={() => dispatch({ type: "resetAll" })}
          className="sticky bottom-0 z-10 shadow-lg lg:top-6 lg:bottom-auto lg:shadow-none"
        />
      </div>
    </div>
  );
}
