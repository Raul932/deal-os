"use client";

import { CircleCheck, MessageSquare } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ApiError, createApi, unwrap } from "@/lib/api";
import { formatEur, toCents } from "@/lib/pricing";
import {
  TIER_NAME,
  answerBody,
  answerHeadline,
  type AcceptTier,
  type AnswerKind,
  type ClientAnswer,
  type SharedOffer,
} from "@/lib/share";

// The share token is the key: the answer is sent with no organization.
const publicApi = createApi(() => null);

const BOX = "no-print mx-auto flex w-full max-w-3xl flex-col gap-4 rounded-lg border bg-card p-6 text-sm shadow-sm sm:px-10";
const FIELD =
  "w-full rounded-lg border border-input bg-background px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 aria-invalid:border-severity-hard";
const ACTION = "min-h-11 px-4";

const eur = (x: number) => formatEur(toCents(x));

/** A refused or failed answer, as the client reads it. */
function failureMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 422) {
    const body = error.body;
    const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : null;
    if (typeof detail === "string") return detail;
    return "Check your name and note, then send it again.";
  }
  return "Your answer wasn't sent. Try again in a moment.";
}

/** The backend's reason for a refused (409) answer: already answered, or the offer changed. */
function conflictMessage(error: ApiError): string {
  const body = error.body;
  const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : null;
  return typeof detail === "string" && detail !== "" ? detail : "This offer can no longer be answered";
}

/**
 * The client's answer under the offer (#131). Open link (the deal is Draft or Sent, not
 * answered): "Ask for changes" and "Accept offer", each opening a short form (name, optional note;
 * for an accept with Tier 2 extras, what is accepted). Answered: the answer, and no buttons. Closed
 * with no answer (Won, Lost or archived by the rep): nothing. Hidden in print.
 */
export function AnswerForm({ token, offer }: { token: string; offer: SharedOffer }) {
  const router = useRouter();
  // The backend's view after a sent answer, until the refreshed page brings the same.
  const [sent, setSent] = useState<SharedOffer | null>(null);
  const [kind, setKind] = useState<AnswerKind | null>(null);
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [tier, setTier] = useState<AcceptTier>("tier1");
  const [nameMissing, setNameMissing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sending = useRef(false);
  const ids = useId();

  const shown = sent ?? offer;
  const answer = shown.answer ?? null;
  if (answer) return <AnswerBanner answer={answer} />;
  if (!shown.can_answer) return null;

  if (kind === null) {
    return (
      <section aria-label="Your answer" className={`${BOX} border-border sm:flex-row sm:flex-wrap sm:items-center`}>
        <p className="min-w-60 flex-1 text-base">Ready to go ahead, or want something changed?</p>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" className={ACTION} onClick={() => setKind("changes")}>
            Ask for changes
          </Button>
          <Button className={ACTION} onClick={() => setKind("accepted")}>
            Accept offer
          </Button>
        </div>
      </section>
    );
  }

  const accepting = kind === "accepted";
  const title = accepting ? "Accept this offer" : "Ask for changes";
  const hasTier2 = shown.has_tier2 ?? false;
  // The total this page shows for what is being accepted: the backend prices the accept at it.
  const shownTotal = hasTier2 && tier === "tier2" ? shown.tier2_total_eur : shown.tier1_total_eur;

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (kind === null || sending.current) return;
    if (name.trim() === "") {
      setNameMissing(true);
      return;
    }
    sending.current = true;
    setBusy(true);
    setError(null);
    try {
      const next = await unwrap(
        publicApi.POST("/api/share/{token}/answer", {
          params: { path: { token } },
          body: answerBody(kind, { name, note, tier }, hasTier2, shownTotal),
        }),
      );
      setSent(next);
      router.refresh();
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        setError(conflictMessage(failure));
        router.refresh();
      } else {
        setError(failureMessage(failure));
      }
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby={`${ids}-title`} className={`${BOX} border-border`}>
      <h2 id={`${ids}-title`} className="text-base font-semibold">
        {title}
      </h2>
      <form noValidate onSubmit={(event) => void submit(event)} className="flex flex-col gap-4">
        {accepting && hasTier2 && (
          <fieldset className="flex flex-col gap-1">
            <legend className="mb-1 font-medium">What are you accepting?</legend>
            {(["tier1", "tier2"] as const).map((value) => (
              <label key={value} className="flex min-h-11 cursor-pointer items-center gap-3">
                <input
                  type="radio"
                  name={`${ids}-tier`}
                  value={value}
                  checked={tier === value}
                  onChange={() => setTier(value)}
                  className="size-5 accent-primary"
                />
                <span className="tabular-nums">
                  {TIER_NAME[value]} · {eur(value === "tier1" ? shown.tier1_total_eur : shown.tier2_total_eur)}
                </span>
              </label>
            ))}
          </fieldset>
        )}
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${ids}-name`} className="font-medium">
            Your name
          </label>
          <input
            id={`${ids}-name`}
            type="text"
            autoComplete="name"
            maxLength={80}
            required
            value={name}
            aria-invalid={nameMissing}
            aria-describedby={nameMissing ? `${ids}-name-error` : undefined}
            onChange={(event) => {
              setName(event.target.value);
              setNameMissing(false);
            }}
            className={`${FIELD} h-11`}
          />
          {nameMissing && (
            <p id={`${ids}-name-error`} className="text-severity-hard">
              Enter your name
            </p>
          )}
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${ids}-note`} className="font-medium">
            Note (optional)
          </label>
          <textarea
            id={`${ids}-note`}
            rows={3}
            maxLength={1000}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            className={`${FIELD} py-2.5`}
          />
        </div>
        {error && (
          <p role="alert" className="text-severity-hard">
            {error}{" "}
            {error.includes("reload") && (
              <button type="button" className="underline" onClick={() => window.location.reload()}>
                Reload
              </button>
            )}
          </p>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            className={ACTION}
            disabled={busy}
            onClick={() => {
              setKind(null);
              setError(null);
              setNameMissing(false);
            }}
          >
            Cancel
          </Button>
          <Button type="submit" className={ACTION} disabled={busy}>
            {busy ? "Sending" : accepting ? "Accept offer" : "Send"}
          </Button>
        </div>
      </form>
    </section>
  );
}

/** An answered link: who accepted, what and for how much, or the change request. No buttons. */
export function AnswerBanner({ answer }: { answer: ClientAnswer }) {
  const accepted = answer.kind === "accepted";
  return (
    <section
      aria-label="Your answer"
      className={`${BOX} gap-1 ${accepted ? "border-severity-clean" : "border-border"}`}
    >
      <p className={`flex items-center gap-2 font-semibold ${accepted ? "text-severity-clean" : ""}`}>
        {accepted ? (
          <CircleCheck aria-hidden className="size-4 shrink-0" />
        ) : (
          <MessageSquare aria-hidden className="size-4 shrink-0" />
        )}
        {answerHeadline(answer)}
      </p>
      {accepted && answer.tier && answer.total_eur != null && (
        <p className="tabular-nums">
          {TIER_NAME[answer.tier]} · {eur(answer.total_eur)}
        </p>
      )}
      {answer.note && <p className="text-muted-foreground">“{answer.note}”</p>}
      {!accepted && <p className="text-muted-foreground">You can answer again once the offer is updated.</p>}
    </section>
  );
}
