import type { ReactNode } from "react";

import { stageLabel } from "@/lib/funnel";
import type { Offer } from "@/lib/offer-state";
import { formatEur, toCents } from "@/lib/pricing";

const NOT_STATED = "Not stated";

const list = (values: readonly string[]) => (values.length > 0 ? values.join(", ") : NOT_STATED);

/** The brief the offer was built from: what the brand asked for, next to what it gets. */
export function BriefSummary({ offer }: { offer: Offer }) {
  const brief = offer.parsed_brief;
  const budget = brief.budget_eur;
  const ages = brief.target_age_bands;
  const countries = brief.target_countries;
  const audience =
    ages.length === 0 && countries.length === 0
      ? NOT_STATED
      : [ages.join(", "), countries.join(", ")].filter(Boolean).join(" · ");
  const competitors =
    offer.competitors.length > 0
      ? `${offer.competitors.join(", ")} · ${offer.cooldown_days}-day cooldown`
      : NOT_STATED;

  return (
    <section aria-labelledby="brief-heading" className="rounded-xl border border-border bg-card p-5">
      <h2 id="brief-heading" className="text-sm font-medium text-muted-foreground">
        The brief
      </h2>
      <dl className="mt-3 grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2 xl:grid-cols-3">
        <Item label="Budget">
          {budget === null || budget === undefined ? NOT_STATED : formatEur(toCents(budget))}
        </Item>
        <Item label="Audience">
          {audience}
          {brief.target_default && audience !== NOT_STATED ? (
            <span className="block text-xs text-muted-foreground">
              default for {brief.target_default}, not the brand&apos;s measured audience
            </span>
          ) : null}
        </Item>
        <Item label="Timeline">{brief.timeline?.trim() || NOT_STATED}</Item>
        <Item label="Objectives">
          <Lines values={brief.objectives} />
        </Item>
        <Item label="Stage">{stageLabel(brief.objective_stage)}</Item>
        <Item label="Mandatory messages">
          <Lines values={brief.mandatory_messages} />
        </Item>
        <Item label="Excludes">{list(brief.exclusions)}</Item>
        <Item label="Competitors">{competitors}</Item>
      </dl>
    </section>
  );
}

function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}

function Lines({ values }: { values: readonly string[] }) {
  if (values.length === 0) return <>{NOT_STATED}</>;
  if (values.length === 1) return <>{values[0]}</>;
  return (
    <ul className="flex list-disc flex-col gap-0.5 pl-4">
      {values.map((value) => (
        <li key={value}>{value}</li>
      ))}
    </ul>
  );
}
