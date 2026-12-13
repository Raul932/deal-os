"use client";

import { BadgeCheck, Check, Copy, ExternalLink, MoreHorizontal, ShieldQuestion } from "lucide-react";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { cn } from "cn";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";
import {
  CONTACT_CHANNEL_LABEL,
  CONTACT_KIND_LABEL,
  CONTACT_STATUS_LABEL,
  isContactUsable,
  type BrandContact,
  type ContactStatus,
} from "@/lib/radar";

type StatusChange = (contactId: number, status: ContactStatus) => Promise<BrandContact>;

const patchContactStatus: StatusChange = (contactId, status) =>
  unwrap(
    api.PATCH("/api/brand-contacts/{contact_id}", {
      params: { path: { contact_id: contactId } },
      body: { status },
    }),
  );

const ACTIONS: { status: ContactStatus; label: string }[] = [
  { status: "verified", label: "Mark verified" },
  { status: "bounced", label: "Mark bounced" },
  { status: "opted_out", label: "Mark opted out" },
];

const PILL = "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-sm font-medium";
const ICON_BUTTON =
  "inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50";

/** The brand's best public contact: where it was found, and how a rep marks it after writing. */
export function ContactRow({
  contact: initial,
  onStatusChange = patchContactStatus,
}: {
  contact: BrandContact | null | undefined;
  onStatusChange?: StatusChange;
}) {
  const router = useRouter();
  const [contact, setContact] = useState(initial ?? null);
  // The same contact shows on several cards. After a status change the server re-reads every
  // card (router.refresh), so new props replace this card's copy.
  const [seen, setSeen] = useState(initial);
  if (initial !== seen) {
    setSeen(initial);
    setContact(initial ?? null);
  }
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  // A ref, not state: a second pick must not send a second request before the re-render.
  const savingRef = useRef(false);

  if (!isContactUsable(contact)) {
    return <p className="text-sm text-muted-foreground">No contact found yet</p>;
  }

  async function mark(status: ContactStatus) {
    if (!contact || savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setError(null);
    try {
      setContact(await onStatusChange(contact.id, status));
      router.refresh();
    } catch (e) {
      setError(briefErrorMessage(e));
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  async function copy() {
    if (!contact) return;
    try {
      await navigator.clipboard.writeText(contact.value);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  const verified = contact.status === "verified";
  const StatusIcon = verified ? BadgeCheck : ShieldQuestion;
  const CopyIcon = copied ? Check : Copy;

  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <span className="inline-flex min-w-0 items-center gap-1">
          {contact.channel === "form" ? (
            // A contact form is a page, not an address: link it rather than print the URL.
            <a
              href={contact.value}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex min-h-11 items-center gap-1.5 rounded-lg px-1 font-medium text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              {CONTACT_CHANNEL_LABEL.form}
              <ExternalLink aria-hidden className="size-4" />
            </a>
          ) : (
            <span className="truncate font-medium">{contact.value}</span>
          )}
          <button
            type="button"
            aria-label={copied ? `Copied ${contact.value}` : `Copy ${contact.value}`}
            onClick={copy}
            className={ICON_BUTTON}
          >
            <CopyIcon aria-hidden className="size-4" />
          </button>
        </span>
        <span className="text-muted-foreground">
          {/* The form link already says "Contact form". */}
          {contact.channel === "form" ? null : `${CONTACT_CHANNEL_LABEL[contact.channel]} · `}
          {CONTACT_KIND_LABEL[contact.kind]}
        </span>
        <span
          className={cn(
            PILL,
            verified
              ? "border-severity-clean/30 bg-severity-clean/15 text-severity-clean"
              : "border-severity-soft/30 bg-severity-soft/15 text-severity-soft",
          )}
        >
          <StatusIcon aria-hidden className="size-4" />
          {CONTACT_STATUS_LABEL[contact.status]}
        </span>
        <a
          href={contact.source_url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex min-h-11 items-center gap-1.5 rounded-lg px-1 font-medium text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          Source
          <ExternalLink aria-hidden className="size-4" />
        </a>
        <DropdownMenu>
          <DropdownMenuTrigger
            aria-label={`Contact actions for ${contact.value}`}
            disabled={saving}
            className={ICON_BUTTON}
          >
            <MoreHorizontal aria-hidden className="size-4" />
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-48">
            {ACTIONS.filter((a) => a.status !== contact.status).map((a) => (
              <DropdownMenuItem
                key={a.status}
                className="min-h-11"
                variant={a.status === "verified" ? "default" : "destructive"}
                onClick={() => void mark(a.status)}
              >
                {a.label}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
