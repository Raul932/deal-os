"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, ApiError, BackendUnreachableError, unwrap } from "@/lib/api";
import { selectOrg, type Organization } from "@/lib/org-select";
import { RunError, streamRun, upsertStep, type RunEvent } from "@/lib/sse";
import type { components } from "@/lib/types";

type Offer = components["schemas"]["Offer"];

/** The offer ID in the backend stub's fixture (`contracts/mocks/offer.json`). */
const STUB_OFFER_ID = 1;

const eur = new Intl.NumberFormat("en-GB", { style: "currency", currency: "EUR", maximumFractionDigits: 0 });

function describeError(error: unknown): string {
  if (error instanceof BackendUnreachableError) return "Backend unreachable: start it with `pnpm dev`.";
  if (error instanceof ApiError || error instanceof RunError) return error.message;
  return error instanceof Error ? error.message : String(error);
}

type Load =
  | { state: "loading" }
  | { state: "error"; message: string }
  | { state: "ready"; org: Organization | null; offer: Offer };

export function G0Panel() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [steps, setSteps] = useState<RunEvent[]>([]);
  const [run, setRun] = useState<
    { state: "idle" } | { state: "running" } | { state: "done"; offerId: number } | { state: "error"; message: string }
  >({ state: "idle" });
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const org = await selectOrg();
        const offer = await unwrap(
          api.GET("/api/offers/{offer_id}", { params: { path: { offer_id: STUB_OFFER_ID } } }),
        );
        if (!cancelled) setLoad({ state: "ready", org, offer });
      } catch (error) {
        if (!cancelled) setLoad({ state: "error", message: describeError(error) });
      }
    })();
    return () => {
      cancelled = true;
      abort.current?.abort();
    };
  }, []);

  async function runStubBrief(offer: Offer) {
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    setSteps([]);
    setRun({ state: "running" });
    try {
      const offerId = await streamRun("/api/briefs/run", {
        body: { brief: offer.parsed_brief, competitors: offer.competitors },
        onEvent: (event) => setSteps((current) => upsertStep(current, event)),
        signal: controller.signal,
      });
      setRun({ state: "done", offerId });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      setRun({ state: "error", message: describeError(error) });
    }
  }

  if (load.state === "loading") return <p className="mt-8 text-sm text-muted-foreground">Loading the stub offer…</p>;
  if (load.state === "error") {
    return (
      <p role="alert" className="mt-8 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
        {load.message}
      </p>
    );
  }

  const { org, offer } = load;
  return (
    <div className="mt-8 space-y-8">
      <section className="rounded-xl border border-border bg-card p-5">
        <p className="text-sm text-muted-foreground">
          Organization: {org ? `${org.name} (X-Org-Id ${org.id})` : "none"}
        </p>
        <h2 className="mt-2 text-lg font-semibold">
          Offer #{offer.id} · {offer.brand}
        </h2>
        <table className="mt-4 w-full text-sm">
          <thead className="text-left text-muted-foreground">
            <tr>
              <th className="py-2 font-medium">Creator</th>
              <th className="py-2 text-right font-medium">Price</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {offer.tier1.creators.map((creator) => (
              <tr key={creator.creator_id}>
                <td className="py-2">{creator.name}</td>
                <td className="py-2 text-right tabular-nums">{eur.format(creator.price_eur)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="font-semibold">
              <td className="pt-3">Total (tier 1)</td>
              <td className="pt-3 text-right tabular-nums">{eur.format(offer.tier1.total_eur)}</td>
            </tr>
          </tfoot>
        </table>
      </section>

      <section>
        <Button className="min-h-11 px-4" disabled={run.state === "running"} onClick={() => runStubBrief(offer)}>
          {run.state === "running" ? "Running…" : "Run stub brief"}
        </Button>
        {steps.length > 0 && (
          <ol className="mt-4 space-y-1 text-sm">
            {steps.map((step) => (
              <li key={step.step} className="flex gap-3">
                <span className="w-16 text-muted-foreground">{step.status}</span>
                <span className="font-medium">{step.step}</span>
                <span className="text-muted-foreground">{step.detail}</span>
              </li>
            ))}
          </ol>
        )}
        <div aria-live="polite" className="mt-3 text-sm">
          {run.state === "done" && <p>Run finished: offer #{run.offerId}</p>}
          {run.state === "error" && <p role="alert" className="text-destructive">{run.message}</p>}
        </div>
      </section>
    </div>
  );
}
