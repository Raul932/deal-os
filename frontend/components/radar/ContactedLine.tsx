"use client";

import { MailCheck } from "lucide-react";
import { contactedLine, type BrandOutreach } from "@/lib/radar";
import { useNow } from "@/lib/use-now";

/**
 * "Contacted 2 days ago · Email" (#160): when a rep last copied a pitch for the brand or opened
 * its contact form. Days are counted in the browser's time zone, so it renders after hydration.
 */
export function ContactedLine({ outreach }: { outreach: BrandOutreach | null | undefined }) {
  const now = useNow();
  if (!outreach || !now) return null;
  return (
    <p className="inline-flex items-center gap-1.5 text-sm text-muted-foreground">
      <MailCheck aria-hidden className="size-4" />
      {contactedLine(outreach, now)}
    </p>
  );
}
