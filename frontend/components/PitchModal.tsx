"use client";

import { Check, Copy, ExternalLink, FileDown, Mail, RotateCcw, TriangleAlert } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { cn } from "cn";

import { PitchToLine } from "@/components/pitch/PitchToLine";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";
import {
  emailText,
  formText,
  savePrintPayload,
  stripLink,
  type PitchEmail,
  type PitchRequest,
} from "@/lib/pitch";
import { isContactUsable, type BrandOutreach, type OutreachCreate } from "@/lib/radar";

export type PitchAction = "copy_email" | "copy_form" | "open_form";

type FetchPitch = (request: PitchRequest, signal: AbortSignal) => Promise<PitchEmail>;

const postPitch: FetchPitch = (body, signal) => unwrap(api.POST("/api/pitches", { body, signal }));

type LogOutreach = (body: OutreachCreate) => Promise<BrandOutreach>;

const postOutreach: LogOutreach = (body) => unwrap(api.POST("/api/brand-outreach", { body }));

/** The outreach log's fields that come from the pitch request: the brand and where it came from. */
function outreachBase(request: PitchRequest, brand: string): Omit<OutreachCreate, "action" | "contact_id"> {
  return {
    brand,
    ...(request.offer_id != null ? { offer_id: request.offer_id } : {}),
    ...(request.campaign_id != null ? { campaign_id: request.campaign_id } : {}),
  };
}

const ACTION = "min-h-11 gap-2 px-4";
/** How long after a logged copy or open another one is ignored. */
const DOUBLE_CLICK_MS = 600;
const COPIED_MS = 2500;
const FIELD =
  "w-full rounded-lg border border-input bg-card px-3 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring";

interface PitchModalProps {
  request: PitchRequest;
  brand: string;
  /** The partner warning of a Radar opportunity, shown above the pitch. */
  warning?: string | null;
  open: boolean;
  onOpenChange(open: boolean): void;
  /** Called after a successful copy or open, before it is logged. */
  onCopied?(action: PitchAction, contactId: number | null): void;
  /** Called once a copy or open is in the outreach log (#160), e.g. to re-read the page. */
  onLogged?(): void;
  /** Injectable for tests; defaults to `POST /api/pitches`. */
  fetchPitch?: FetchPitch;
  /** Injectable for tests; defaults to `POST /api/brand-outreach`. */
  logOutreach?: LogOutreach;
}

/**
 * The pitch for one brand (#37): written by the backend (every number from code, AC-10), then
 * edited and copied by the rep, who sends it by hand. Nothing here sends anything. Edits live
 * only while the modal is open: closing it discards them.
 */
export function PitchModal({
  request,
  brand,
  warning,
  open,
  onOpenChange,
  onCopied,
  onLogged,
  fetchPitch = postPitch,
  logOutreach = postOutreach,
}: PitchModalProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col gap-4 sm:max-w-2xl">
        <DialogHeader className="pr-10">
          <DialogTitle>Pitch for {brand}</DialogTitle>
          <DialogDescription>Edit it, copy it and send it yourself. DealSeek never sends it.</DialogDescription>
        </DialogHeader>
        {warning ? (
          <p className="flex items-start gap-2 rounded-lg border border-severity-soft/30 bg-severity-soft/10 p-3 text-sm text-severity-soft">
            <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            {warning}
          </p>
        ) : null}
        {/* Mounted only while open: closing unmounts it, which aborts the request and drops edits. */}
        <PitchLoader
          request={request}
          brand={brand}
          fetchPitch={fetchPitch}
          onCopied={onCopied}
          onLogged={onLogged}
          logOutreach={logOutreach}
        />
      </DialogContent>
    </Dialog>
  );
}

type Load = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; pitch: PitchEmail };

function PitchLoader({
  request,
  brand,
  fetchPitch,
  onCopied,
  onLogged,
  logOutreach,
}: {
  request: PitchRequest;
  brand: string;
  fetchPitch: FetchPitch;
  onCopied?: PitchModalProps["onCopied"];
  onLogged?: PitchModalProps["onLogged"];
  logOutreach: LogOutreach;
}) {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);
  const requestKey = JSON.stringify(request);

  useEffect(() => {
    const controller = new AbortController();
    const body = JSON.parse(requestKey) as PitchRequest;
    fetchPitch(body, controller.signal).then(
      (pitch) => {
        if (!controller.signal.aborted) setLoad({ kind: "ready", pitch });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setLoad({ kind: "error", message: briefErrorMessage(error) });
      },
    );
    return () => controller.abort();
  }, [requestKey, attempt, fetchPitch]);

  function retry() {
    setLoad({ kind: "loading" });
    setAttempt((n) => n + 1);
  }

  if (load.kind === "loading") {
    return (
      <div role="status" className="flex flex-col gap-3 py-2">
        <p className="text-sm text-muted-foreground">Writing the pitch…</p>
        <div aria-hidden className="h-11 animate-pulse rounded-lg bg-muted" />
        <div aria-hidden className="h-48 animate-pulse rounded-lg bg-muted" />
      </div>
    );
  }
  if (load.kind === "error") {
    return (
      <div className="flex flex-col items-start gap-3 py-2">
        <p role="alert" className="text-sm text-destructive">
          {load.message}
        </p>
        <Button variant="outline" className={ACTION} onClick={retry}>
          <RotateCcw aria-hidden className="size-4" />
          Try again
        </Button>
      </div>
    );
  }
  return (
    <PitchEditor
      pitch={load.pitch}
      brand={brand}
      request={request}
      onCopied={onCopied}
      onLogged={onLogged}
      logOutreach={logOutreach}
    />
  );
}

type CopyState =
  | { kind: "idle" }
  | { kind: "copied"; action: PitchAction }
  | { kind: "failed"; text: string };

const COPY_LABEL: Record<"copy_email" | "copy_form", string> = {
  copy_email: "Copy email",
  copy_form: "Copy for contact form",
};

function PitchEditor({
  pitch,
  brand,
  request,
  onCopied,
  onLogged,
  logOutreach,
}: {
  pitch: PitchEmail;
  brand: string;
  request: PitchRequest;
  onCopied?: PitchModalProps["onCopied"];
  onLogged?: PitchModalProps["onLogged"];
  logOutreach: LogOutreach;
}) {
  const [subject, setSubject] = useState(pitch.subject);
  const [body, setBody] = useState(pitch.body);
  const [copy, setCopy] = useState<CopyState>({ kind: "idle" });
  const [notLogged, setNotLogged] = useState(false);
  // One copy or open at a time: a double click must not log twice, refresh twice or open two tabs.
  const busy = useRef(false);
  const subjectId = useId();
  const bodyId = useId();
  const evidence = pitch.evidence_bullets;
  const contact = isContactUsable(pitch.contact) ? pitch.contact : null;

  useEffect(() => {
    if (copy.kind !== "copied") return;
    const timer = window.setTimeout(() => setCopy({ kind: "idle" }), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [copy]);

  async function copyText(action: "copy_email" | "copy_form") {
    if (busy.current) return;
    busy.current = true;
    const text = action === "copy_email" ? emailText({ subject, body, evidence }) : formText({ body, evidence });
    try {
      // No clipboard outside a secure context: the TypeError lands in the catch too.
      await navigator.clipboard.writeText(text);
    } catch {
      busy.current = false;
      setCopy({ kind: "failed", text });
      return;
    }
    setCopy({ kind: "copied", action });
    done(action);
  }

  /** The copy or open happened: report it and log it (#160). A failed log never undoes it. */
  function done(action: PitchAction) {
    const contactId = contact?.id ?? null;
    onCopied?.(action, contactId);
    setNotLogged(false);
    logOutreach({
      ...outreachBase(request, brand),
      action,
      ...(contactId != null ? { contact_id: contactId } : {}),
    }).then(
      () => onLogged?.(),
      () => setNotLogged(true),
    ).finally(() => {
      // Hold a moment past the log: a double click's second press can land after it settled.
      window.setTimeout(() => {
        busy.current = false;
      }, DOUBLE_CLICK_MS);
    });
  }

  function openForm() {
    if (contact?.channel !== "form" || busy.current) return;
    busy.current = true;
    window.open(contact.value, "_blank", "noopener,noreferrer");
    done("open_form");
  }

  function openPdf() {
    const key = savePrintPayload({ brand, to: contact?.value ?? null, subject, body, evidence });
    window.open(`/pitch/print?key=${encodeURIComponent(key)}`, "_blank", "noopener");
  }

  return (
    <>
      <div className="-mx-4 flex min-h-0 flex-col gap-4 overflow-y-auto px-4">
        <PitchToLine contact={contact} />
        <div className="flex flex-col gap-1.5">
          <label htmlFor={subjectId} className="text-sm font-medium">
            Subject
          </label>
          <input
            id={subjectId}
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            className={cn(FIELD, "h-11")}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={bodyId} className="text-sm font-medium">
            Body
          </label>
          <textarea
            id={bodyId}
            value={body}
            onChange={(e) => setBody(e.target.value)}
            rows={12}
            className={cn(FIELD, "resize-y py-2 leading-relaxed")}
          />
        </div>
        {evidence.length > 0 ? (
          <section aria-label="Evidence" className="flex flex-col gap-1.5">
            <h3 className="text-sm font-medium">Evidence</h3>
            <ul className="flex flex-col gap-1 text-sm text-muted-foreground">
              {evidence.map((line, i) => (
                <EvidenceLine key={`${i}-${line}`} line={line} />
              ))}
            </ul>
          </section>
        ) : null}
        {copy.kind === "failed" ? (
          <label className="flex flex-col gap-1.5 rounded-lg border border-border bg-muted/40 p-3 text-xs text-muted-foreground">
            Copying didn&apos;t work here. Copy the text yourself:
            <textarea
              readOnly
              autoFocus
              rows={6}
              value={copy.text}
              onFocus={(event) => event.currentTarget.select()}
              className={cn(FIELD, "py-2")}
            />
          </label>
        ) : null}
      </div>
      <div className="-mx-4 -mb-4 flex flex-wrap justify-end gap-2 rounded-b-xl border-t bg-muted/50 p-4">
        {notLogged ? (
          <p className="mr-auto self-center text-xs text-muted-foreground">Not logged</p>
        ) : null}
        <Button variant="outline" className={ACTION} onClick={openPdf}>
          <FileDown aria-hidden className="size-4" />
          PDF
        </Button>
        {(["copy_form", "copy_email"] as const).map((action) => {
          const copied = copy.kind === "copied" && copy.action === action;
          const Icon = copied ? Check : Copy;
          return (
            <Button
              key={action}
              variant={action === "copy_email" ? "default" : "outline"}
              className={ACTION}
              onClick={() => void copyText(action)}
            >
              <Icon aria-hidden className="size-4" />
              {copied ? "Copied" : COPY_LABEL[action]}
            </Button>
          );
        })}
        {contact?.channel === "form" ? (
          <Button variant="outline" className={ACTION} onClick={openForm}>
            <ExternalLink aria-hidden className="size-4" />
            Open form
          </Button>
        ) : null}
        <span role="status" className="sr-only">
          {copy.kind === "copied" ? "Pitch copied" : ""}
        </span>
      </div>
    </>
  );
}

/** One evidence bullet, its trailing link made clickable. */
function EvidenceLine({ line }: { line: string }) {
  const text = stripLink(line);
  const url = text === line ? null : line.slice(text.length).replace(/^ · /, "").trim();
  return (
    <li className="flex flex-wrap items-baseline gap-x-1.5">
      <span>{text}</span>
      {url ? (
        <a
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex min-h-11 items-center font-medium break-all text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {url}
        </a>
      ) : null}
    </li>
  );
}

/** "Write pitch": opens the pitch modal for one brand; owns its open state. */
export function WritePitchButton({
  request,
  brand,
  warning,
  className,
  unsaved = 0,
}: {
  request: PitchRequest;
  brand: string;
  warning?: string | null;
  className?: string;
  /** Unsaved edits of the offer: the pitch is written from the last saved offer, so it waits for a save. */
  unsaved?: number;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const noteId = useId();
  const stale = unsaved > 0;
  return (
    <>
      <Button
        variant="outline"
        className={cn(ACTION, className)}
        aria-label={`Write pitch for ${brand}`}
        disabled={stale}
        aria-describedby={stale ? noteId : undefined}
        onClick={() => setOpen(true)}
      >
        <Mail aria-hidden className="size-4" />
        Write pitch
      </Button>
      {stale ? (
        <p id={noteId} className="basis-full text-xs text-muted-foreground">
          Save first: the pitch uses the last saved offer.
        </p>
      ) : null}
      <PitchModal
        request={request}
        brand={brand}
        warning={warning}
        open={open}
        onOpenChange={setOpen}
        // The card and the offer header show "Contacted today" once the server re-reads them.
        onLogged={() => router.refresh()}
      />
    </>
  );
}
