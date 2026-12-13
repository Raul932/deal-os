"use client";

import { Check, Copy, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import type { Offer } from "@/lib/offer-state";
import { proofErrorMessage, proofFor, type CreatorTracking } from "@/lib/results";
import { ProofReportView } from "./ProofReportView";

const INPUT =
  "h-11 min-w-0 flex-1 rounded-lg border border-input bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring";
const COPIED_MS = 2500;

/** Changes the deal on the page from what it is now, so two answers never undo each other. */
export type OfferUpdate = (update: (current: Offer) => Offer) => void;

/** Copies `text`; says "Copied" for a moment, or shows the text to copy by hand. */
function CopyButton({ text, label }: { text: string; label: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");

  useEffect(() => {
    if (state !== "copied") return;
    const timer = window.setTimeout(() => setState("idle"), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [state]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      setState("failed");
    }
  }

  return (
    <>
      <Button variant="outline" size="sm" className="min-h-9 gap-1.5" aria-label={label} onClick={() => void copy()}>
        {state === "copied" ? <Check aria-hidden className="size-4" /> : <Copy aria-hidden className="size-4" />}
        {state === "copied" ? "Copied" : "Copy"}
      </Button>
      {state === "failed" ? <span className="text-xs text-muted-foreground">Copy it yourself.</span> : null}
    </>
  );
}

/** One included creator: the link and the code to send, the post URL to check, the report. */
function CreatorResults({ offer, entry, onOffer }: { offer: Offer; entry: CreatorTracking; onOffer: OfferUpdate }) {
  const report = proofFor(offer, entry.creator_id);
  const [url, setUrl] = useState(report?.url ?? "");
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const busy = useRef(false);
  const abort = useRef<AbortController | null>(null);
  const inputId = `proof-url-${entry.creator_id}`;

  // Leaving the page, or hiding it in Activity, stops the request and drops its stale result.
  useEffect(
    () => () => {
      abort.current?.abort();
      abort.current = null;
      busy.current = false;
      setChecking(false);
      setError(null);
    },
    [],
  );

  async function check() {
    const pasted = url.trim();
    if (!pasted || busy.current) return;
    busy.current = true;
    setChecking(true);
    setError(null);
    const controller = new AbortController();
    abort.current = controller;
    try {
      const next = await unwrap(
        api.POST("/api/proof", {
          body: { offer_id: offer.id, creator_id: entry.creator_id, url: pasted },
          signal: controller.signal,
        }),
      );
      if (controller.signal.aborted) return;
      onOffer((current) => ({
        ...current,
        proofs: [...current.proofs.filter((p) => p.creator_id !== next.creator_id), next],
      }));
    } catch (e) {
      if (controller.signal.aborted) return;
      setError(proofErrorMessage(e));
    } finally {
      if (!controller.signal.aborted) {
        busy.current = false;
        setChecking(false);
      }
    }
  }

  return (
    <li aria-label={entry.name} className="flex flex-col gap-3 p-4">
      <p className="font-medium">{entry.name}</p>
      <div className="flex flex-col gap-1.5 text-sm">
        {entry.link ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-muted-foreground">Tracked link</span>
            <code className="min-w-0 break-all rounded bg-muted px-1.5 py-0.5 text-xs">{entry.link}</code>
            <CopyButton text={entry.link} label={`Copy ${entry.name}'s tracked link`} />
          </div>
        ) : (
          <p className="text-muted-foreground">Add the landing page to get tracked links</p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-muted-foreground">Promo code</span>
          <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{entry.code}</code>
          <CopyButton text={entry.code} label={`Copy ${entry.name}'s promo code`} />
        </div>
      </div>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void check();
        }}
      >
        <label htmlFor={inputId} className="sr-only">
          {`${entry.name}'s published post`}
        </label>
        <input
          id={inputId}
          type="url"
          inputMode="url"
          placeholder="YouTube or TikTok link to the published post"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          className={INPUT}
        />
        <Button type="submit" className="min-h-11 gap-2 px-4" disabled={checking || url.trim() === ""}>
          <Search aria-hidden className="size-4" />
          {checking ? "Checking…" : report ? "Check again" : "Check post"}
        </Button>
      </form>
      {error ? <ErrorNote message={error} /> : null}
      {report ? <ProofReportView report={report} /> : null}
    </li>
  );
}

/**
 * Results on a Won deal (#131 Part C, #41). The landing page gives every included creator a
 * tracked link; each has a promo code from the start. Pasting the creator's published post runs
 * the proof check; the report stays on the deal and a new check replaces it.
 */
export function ResultsSection({ offer, onOffer }: { offer: Offer; onOffer: OfferUpdate }) {
  const [landing, setLanding] = useState(offer.landing_url ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const savingRef = useRef(false);
  const saveAbort = useRef<AbortController | null>(null);
  const unchanged = landing.trim() === (offer.landing_url ?? "");

  // Leaving the page, or hiding it in Activity, stops the request and drops its stale result.
  useEffect(
    () => () => {
      saveAbort.current?.abort();
      saveAbort.current = null;
      savingRef.current = false;
      setSaving(false);
      setError(null);
    },
    [],
  );

  async function saveLanding() {
    if (savingRef.current || unchanged) return;
    savingRef.current = true;
    setSaving(true);
    setError(null);
    const controller = new AbortController();
    saveAbort.current = controller;
    try {
      const next = await unwrap(
        api.PATCH("/api/offers/{offer_id}", {
          params: { path: { offer_id: offer.id } },
          body: { landing_url: landing.trim() },
          signal: controller.signal,
        }),
      );
      if (controller.signal.aborted) return;
      setLanding(next.landing_url ?? "");
      onOffer((current) => ({ ...current, landing_url: next.landing_url, tracking: next.tracking, proofs: next.proofs }));
    } catch (e) {
      if (controller.signal.aborted) return;
      setError(`Not saved. ${proofErrorMessage(e)}`);
    } finally {
      if (!controller.signal.aborted) {
        savingRef.current = false;
        setSaving(false);
      }
    }
  }

  return (
    <section aria-labelledby="results" className="flex flex-col gap-4">
      <h2 id="results" className="text-lg font-semibold">
        Results
      </h2>
      <form
        className="flex flex-col gap-1.5"
        onSubmit={(event) => {
          event.preventDefault();
          void saveLanding();
        }}
      >
        <label htmlFor="landing-url" className="text-sm font-medium">
          Landing page
        </label>
        <div className="flex flex-wrap gap-2">
          <input
            id="landing-url"
            type="url"
            inputMode="url"
            placeholder="https://brand.example/campaign"
            value={landing}
            onChange={(event) => setLanding(event.target.value)}
            className={INPUT}
          />
          <Button type="submit" variant="outline" className="min-h-11 px-4" disabled={saving || unchanged}>
            {saving ? "Saving…" : "Save landing page"}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          Each creator&apos;s tracked link is this page with their own UTM tags.
        </p>
      </form>
      {error ? <ErrorNote message={error} /> : null}
      {offer.tracking.length === 0 ? (
        <p className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
          No creator is in the offer.
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card">
          {offer.tracking.map((entry) => (
            <CreatorResults key={entry.creator_id} offer={offer} entry={entry} onOffer={onOffer} />
          ))}
        </ul>
      )}
    </section>
  );
}
