import { BadgeCheck, ExternalLink, ShieldQuestion } from "lucide-react";
import { cn } from "cn";

import { CONTACT_CHANNEL_LABEL, CONTACT_STATUS_LABEL, isContactUsable } from "@/lib/radar";
import type { PitchContact } from "@/lib/pitch";

export const NO_CONTACT = "No contact found yet: find the brand's address before sending.";

const PILL = "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium";

/** Who the pitch goes to: the brand's best contact, how it is reached, and whether a rep has verified it. */
export function PitchToLine({ contact }: { contact: PitchContact | null | undefined }) {
  // The backend never sends a bounced or opted-out contact; the check keeps that true here too.
  if (!isContactUsable(contact)) {
    return <p className="text-sm text-muted-foreground">{NO_CONTACT}</p>;
  }
  const verified = contact.status === "verified";
  const StatusIcon = verified ? BadgeCheck : ShieldQuestion;
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
      <span className="text-muted-foreground">To</span>
      {contact.channel === "form" ? (
        // A contact form is a page, not an address: link it rather than print the URL.
        <a
          href={contact.value}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 font-medium text-primary underline-offset-4 hover:underline"
        >
          {CONTACT_CHANNEL_LABEL.form}
          <ExternalLink aria-hidden className="size-3.5" />
        </a>
      ) : (
        <>
          <span className="min-w-0 font-medium break-all">{contact.value}</span>
          <span className="text-muted-foreground">{CONTACT_CHANNEL_LABEL[contact.channel]}</span>
        </>
      )}
      <span
        className={cn(
          PILL,
          verified
            ? "border-severity-clean/30 bg-severity-clean/15 text-severity-clean"
            : "border-severity-soft/30 bg-severity-soft/15 text-severity-soft",
        )}
      >
        <StatusIcon aria-hidden className="size-3.5" />
        {CONTACT_STATUS_LABEL[contact.status]}
      </span>
    </p>
  );
}
