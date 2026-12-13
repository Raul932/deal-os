"use client";

import { Swords } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ErrorNote } from "@/components/BriefIntake";
import { RunProgress } from "@/components/RunProgress";
import { Button } from "@/components/ui/button";
import { briefErrorMessage } from "@/lib/brief-form";
import { COUNTER_STEPS, streamRun, upsertStep, type RunEvent } from "@/lib/sse";
import { useBuildLock } from "./BuildLock";

/**
 * Builds a Deal Room offer for the brand, shows the run, then opens the offer. `beside` sits in
 * the same row as the button (the card's Write pitch), above the run's progress.
 */
export function BuildButton({
  opportunityId,
  brand,
  label = "Build counter-campaign",
  beside,
}: {
  opportunityId: number;
  brand: string;
  label?: string;
  beside?: ReactNode;
}) {
  const [steps, setSteps] = useState<RunEvent[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A ref, not state: a double click must not start a second build before the re-render.
  const runningRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const router = useRouter();
  // One build at a time across the whole feed: other cards' buttons wait for this one.
  const lock = useBuildLock();
  const { acquire, release } = lock;

  // Leaving the page stops the stream and frees the button for when the user comes back.
  useEffect(
    () => () => {
      abortRef.current?.abort();
      if (runningRef.current) release();
      runningRef.current = false;
      setRunning(false);
      setSteps([]);
    },
    [release],
  );

  async function build() {
    if (runningRef.current || !acquire()) return;
    runningRef.current = true;
    const controller = new AbortController();
    abortRef.current = controller;
    setRunning(true);
    setError(null);
    setSteps([]);
    try {
      const offerId = await streamRun("/api/radar/opportunities/{opportunity_id}/build", {
        params: { path: { opportunity_id: opportunityId } },
        onEvent: (event) => setSteps((current) => upsertStep(current, event)),
        signal: controller.signal,
      });
      // Stay locked: the console is leaving for the offer.
      router.push(`/offers/${offerId}`);
    } catch (e) {
      if (controller.signal.aborted) return;
      const message = briefErrorMessage(e);
      // A failure can arrive with no event for the step that was running: stop its spinner.
      setSteps((current) =>
        current.map((step) =>
          step.status === "running" ? { ...step, status: "error", detail: step.detail || message } : step,
        ),
      );
      setError(message);
      runningRef.current = false;
      release();
      setRunning(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          className="min-h-11 w-fit gap-2 px-4"
          disabled={running || lock.busy}
          onClick={build}
          aria-label={`${label} for ${brand}`}
        >
          <Swords aria-hidden />
          {running ? "Building…" : label}
        </Button>
        {beside}
      </div>
      {running || steps.length > 0 ? <RunProgress steps={steps} order={COUNTER_STEPS} /> : null}
      {error ? <ErrorNote message={error} /> : null}
    </div>
  );
}
