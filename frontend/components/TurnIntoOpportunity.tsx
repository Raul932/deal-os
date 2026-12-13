"use client";

import { ArrowRight, Target } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { BuildLockProvider } from "@/components/radar/BuildLock";
import { OpportunityCard } from "@/components/radar/OpportunityCard";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";
import type { components } from "@/lib/types";

type Opportunity = components["schemas"]["Opportunity"];

/** Turns an analyzed ad into Radar opportunities (#199) and shows them as Radar's own cards,
 * each with Radar's Build button. The same cards appear in the Market Radar feed. */
export function TurnIntoOpportunity({ analysisId }: { analysisId: number }) {
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<Opportunity[] | null>(null);
  // A ref, not state: a double click must not send a second request before the re-render.
  const workingRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => () => abortRef.current?.abort(), []);
  // The button the rep pressed is gone: keyboard focus moves to what replaced it.
  useEffect(() => {
    if (found) headingRef.current?.focus();
  }, [found]);

  async function turn() {
    if (workingRef.current) return;
    workingRef.current = true;
    setWorking(true);
    setError(null);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const opportunities = await unwrap(
        api.POST("/api/analyze-url/{analysis_id}/opportunities", {
          params: { path: { analysis_id: analysisId } },
          signal: controller.signal,
        }),
      );
      if (controller.signal.aborted) return;
      setFound(opportunities);
    } catch (e) {
      if (controller.signal.aborted) return;
      setError(briefErrorMessage(e));
    } finally {
      if (!controller.signal.aborted) {
        workingRef.current = false;
        setWorking(false);
      }
    }
  }

  if (found) {
    return (
      <div className="flex flex-col gap-3">
        <h4 ref={headingRef} tabIndex={-1} className="text-sm font-semibold outline-none">
          Opportunities
        </h4>
        {found.length === 0 ? (
          <p className="text-sm text-muted-foreground">No opportunity found for this post.</p>
        ) : (
          <BuildLockProvider>
            <ul aria-label="Opportunities from this post" className="flex flex-col gap-3">
              {found.map((o) => (
                <OpportunityCard key={o.id} opportunity={o} />
              ))}
            </ul>
          </BuildLockProvider>
        )}
        <Link
          href="/radar"
          className="inline-flex min-h-11 items-center gap-1 self-start text-sm font-medium text-primary underline-offset-4 hover:underline"
        >
          Open in Market Radar
          <ArrowRight aria-hidden className="size-4" />
        </Link>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-start gap-2">
      <Button type="button" className="min-h-11 gap-2 px-4" disabled={working} onClick={turn}>
        <Target aria-hidden />
        {working ? "Finding opportunities…" : "Turn into opportunity"}
      </Button>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
