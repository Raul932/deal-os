import { TriangleAlert } from "lucide-react";
import { cn } from "cn";
import { formatViews } from "@/lib/creators";
import { FORMAT_LABEL, type DeliverableFormat } from "@/lib/deliverables";
import type { TermLine } from "@/lib/deal-terms";
import type { FunnelStage } from "@/lib/funnel";
import { buildLines, termBuildLines, type BuildLine, type PackageOnScreen } from "@/lib/offer-build";
import { benchReasonLabel, type CreatorEdit, type OfferCreator } from "@/lib/offer-state";
import { formatEur } from "@/lib/pricing";
import { AudienceChips } from "./AudienceChips";
import { CreatorAvatar } from "./CreatorAvatar";
import { FeeEditor } from "./FeeEditor";
import { ConceptList } from "./offer/ConceptList";
import { DeliverablesEditor } from "./offer/DeliverablesEditor";
import { MatchParts } from "./offer/MatchParts";
import { RoleChip } from "./offer/RoleChip";
import { PriceSlider } from "./PriceSlider";
import { SeverityBadge, SeverityPill } from "./SeverityBadge";

/** The creator's funnel role (#131) and whether it is the brief's stage; shown only. */
interface RoleProps {
  role?: FunnelStage | null;
  serves?: boolean;
}

export type OfferCreatorCardProps =
  | (RoleProps & {
      variant: "editable";
      creator: OfferCreator;
      priceCents: number;
      /** The creator price, one post in the main format; the deliverables are shares of it. */
      unitPriceCents: number;
      /** The package before the deal terms (#131); `priceCents` when none is set. */
      packageCents?: number;
      /** The deal terms set on screen, one build-up line each (#131). */
      terms?: readonly TermLine[];
      /** The CPM `priceCents` works out to over the median views (#131); null without views. */
      cpmCents?: number | null;
      /** The CPM is at the configured multiple of the offer CPM or more: "High price for the reach". */
      highCpm?: boolean;
      edit: CreatorEdit;
      /** The run left this creator out: the card says why (`benchReasonLabel`). */
      benchedAtRun: boolean;
      /** A Won deal (#131): the switch, the deliverables and the CPM or fee are shown, not editable. */
      locked?: boolean;
      onToggle(): void;
      onCpmChange(cpmEur: number): void;
      onCpmReset(): void;
      onFeeChange(feeEur: number): void;
      onFeeReset(): void;
      onQuantity(format: DeliverableFormat, quantity: number): void;
    })
  | (RoleProps & { variant: "blocked"; creator: OfferCreator; priceCents: number });

/**
 * One creator in an offer: the model's brand fit and its reason, badges with their evidence, the
 * in-voice concepts, and on Tier 1 the match parts, the include switch, the deliverables and the
 * CPM or fee editor.
 */
export function OfferCreatorCard(props: OfferCreatorCardProps) {
  const { creator, priceCents, variant } = props;
  const blocked = variant === "blocked";
  const included = !blocked && props.edit.included;
  const locked = !blocked && (props.locked ?? false);
  const terms = blocked ? [] : (props.terms ?? []);
  const pkg: PackageOnScreen | undefined = blocked
    ? undefined
    : { quantities: props.edit.deliverables, totalCents: props.packageCents ?? priceCents };

  return (
    <article
      aria-label={creator.name}
      data-included={included}
      className={cn(
        "flex flex-col gap-4 rounded-xl border bg-card p-5 transition-colors",
        included ? "border-border" : "border-dashed border-muted-foreground/50",
        blocked && "border-severity-hard/30",
      )}
    >
      <header className="flex items-center gap-3">
        <CreatorAvatar name={creator.name} src={creator.avatar_url ?? null} size="md" />
        <div className="min-w-0">
          <p className="truncate font-semibold">{creator.name}</p>
          {creator.entity_name && (
            <p className="truncate text-sm text-muted-foreground">{creator.entity_name}</p>
          )}
        </div>
        {!blocked && (
          <p className="ml-auto text-right text-sm text-muted-foreground tabular-nums">
            {Math.round(creator.match_score * 100)}
            <span className="block text-xs">match</span>
          </p>
        )}
      </header>

      <RoleChip role={props.role} serves={props.serves} />

      <BrandFit creator={creator} />

      {!blocked && <MatchParts parts={creator.score_parts} />}

      {!blocked && !creator.bench_reason && <WhyList reasons={creator.why ?? []} />}

      <p className="text-sm text-muted-foreground">
        <span className="font-semibold text-foreground tabular-nums">
          {formatViews(creator.median_views_10)}
        </span>{" "}
        median views, last 10
      </p>

      {creator.audience ? (
        <AudienceChips audience={creator.audience} />
      ) : (
        <p className="text-sm text-muted-foreground">No audience data</p>
      )}

      <Findings creator={creator} />

      <ConceptList name={creator.name} concepts={creator.concepts} />

      {blocked ? (
        <div className="flex flex-col gap-2 border-t border-border pt-4">
          <p className="flex items-baseline justify-between gap-2">
            <span className="text-lg font-semibold tabular-nums">{formatEur(priceCents)}</span>
            <span className="text-sm text-muted-foreground">Not in total</span>
          </p>
          <PriceBuildUp creator={creator} />
        </div>
      ) : (
        <div className="flex flex-col gap-2 border-t border-border pt-4">
          <div className="flex items-center justify-between gap-3">
            <span
              className={cn(
                "text-lg font-semibold tabular-nums",
                !included && "text-muted-foreground line-through",
              )}
            >
              {formatEur(priceCents)}
            </span>
            <IncludeSwitch name={creator.name} checked={included} disabled={locked} onToggle={props.onToggle} />
          </div>
          <CpmAtPrice cpmCents={props.cpmCents ?? null} high={props.highCpm ?? false} />
          {props.edit.feeEur !== null ? (
            props.edit.feeEur !== creator.price_build?.base_eur ? (
              <>
                <p className="text-sm text-muted-foreground">Price edited with the fee</p>
                <BuildList lines={termBuildLines(terms)} />
              </>
            ) : (
              <PriceBuildUp creator={creator} pkg={pkg} terms={terms} />
            )
          ) : props.edit.cpmEur !== creator.cpm_eur ? (
            <>
              <p className="text-sm text-muted-foreground">Price edited with the slider</p>
              <BuildList lines={termBuildLines(terms)} />
            </>
          ) : (
            <PriceBuildUp creator={creator} pkg={pkg} terms={terms} />
          )}
          {props.benchedAtRun && <p className="text-sm text-muted-foreground">{benchReasonLabel(creator)}</p>}
          {(creator.formats ?? []).length > 0 ? (
            <DeliverablesEditor
              creator={creator}
              quantities={props.edit.deliverables}
              priceEur={props.unitPriceCents / 100}
              onQuantity={props.onQuantity}
              disabled={locked}
            />
          ) : (
            <p className="text-sm text-muted-foreground">1 × {FORMAT_LABEL.package}</p>
          )}
          {props.edit.feeEur !== null && creator.price_build ? (
            <FeeEditor
              label={`Base fee for ${creator.name}`}
              valueEur={props.edit.feeEur}
              runFeeEur={creator.price_build.base_eur}
              onChange={props.onFeeChange}
              onReset={props.onFeeReset}
              disabled={locked}
            />
          ) : (
            <PriceSlider
              label={`CPM for ${creator.name}`}
              valueEur={props.edit.cpmEur}
              offerCpmEur={creator.cpm_eur}
              onChange={props.onCpmChange}
              onReset={props.onCpmReset}
              disabled={locked}
            />
          )}
        </div>
      )}
    </article>
  );
}

/**
 * "€35.00 CPM at this price" and, at the configured multiple of the offer CPM or more, "High price
 * for the reach" (#131). Shown only: it never picks, prices or orders a creator.
 */
export function CpmAtPrice({ cpmCents, high }: { cpmCents: number | null; high: boolean }) {
  if (cpmCents === null) return null;
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground">
      <span className="tabular-nums">{formatEur(cpmCents)} CPM at this price</span>
      {high && (
        <span className="inline-flex items-center gap-1 font-medium text-severity-soft">
          <TriangleAlert aria-hidden className="size-3.5" />
          High price for the reach
        </span>
      )}
    </p>
  );
}

/** "Brand fit 8 / 10" and the model's one-line reason; nothing when the run had none. */
function BrandFit({ creator }: { creator: OfferCreator }) {
  if (creator.brand_fit == null) return null;
  return (
    <div className="flex flex-col gap-1">
      <p className="text-sm font-medium tabular-nums">Brand fit {creator.brand_fit} / 10</p>
      {creator.brand_fit_reason && (
        <p className="text-sm text-pretty text-muted-foreground">{creator.brand_fit_reason}</p>
      )}
    </div>
  );
}

/**
 * The lines of the backend's price build-up and the deal terms; only the terms for an offer saved
 * before the build-up existed.
 */
function PriceBuildUp({
  creator,
  pkg,
  terms = [],
}: {
  creator: OfferCreator;
  pkg?: PackageOnScreen;
  terms?: readonly TermLine[];
}) {
  return <BuildList lines={buildLines(creator, pkg, terms)} />;
}

function BuildList({ lines }: { lines: BuildLine[] }) {
  if (lines.length === 0) return null;
  return (
    <ul aria-label="How the price is built" className="flex flex-col gap-1 text-sm">
      {lines.map((line) => (
        <li key={line.what} className="flex items-baseline justify-between gap-3">
          <span className="tabular-nums">{line.what}</span>
          <span className={cn("text-right", line.own ? "font-medium text-primary" : "text-muted-foreground")}>
            {line.why}
          </span>
        </li>
      ))}
    </ul>
  );
}

function Findings({ creator }: { creator: OfferCreator }) {
  if (creator.findings.length === 0) {
    return (
      <div className="flex flex-wrap gap-2">
        <SeverityPill severity="clean" />
      </div>
    );
  }
  return (
    <ul className="flex flex-col gap-3">
      {creator.findings.map((f, i) => (
        // One post can carry several findings (a rival campaign and a cooldown), so the index
        // keeps the keys unique; the list is never reordered.
        <li key={`${f.exposure?.id ?? "none"}-${i}`} className="flex flex-col items-start gap-1.5">
          {f.exposure ? (
            <SeverityBadge exposure={f.exposure} severity={f.severity} />
          ) : (
            <SeverityPill severity={f.severity} />
          )}
          <p className="text-sm text-muted-foreground">{f.reason}</p>
        </li>
      ))}
    </ul>
  );
}

function IncludeSwitch({
  name,
  checked,
  disabled,
  onToggle,
}: {
  name: string;
  checked: boolean;
  disabled: boolean;
  onToggle(): void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={`Include ${name} in offer`}
      disabled={disabled}
      onClick={onToggle}
      className="group inline-flex min-h-11 items-center gap-2 rounded-md px-1 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50"
    >
      <span aria-hidden className="text-muted-foreground group-aria-checked:text-foreground">
        {checked ? "Included" : "Left out"}
      </span>
      <span
        aria-hidden
        className="relative h-7 w-12 rounded-full border-2 border-muted-foreground transition-colors motion-reduce:transition-none group-aria-checked:border-primary group-aria-checked:bg-primary"
      >
        <span className="absolute top-0.5 left-0.5 size-5 rounded-full bg-muted-foreground transition-transform motion-reduce:transition-none group-aria-checked:translate-x-5 group-aria-checked:bg-background" />
      </span>
    </button>
  );
}

/** Why the run put this creator in Tier 1: at most two reasons from the match parts. */
function WhyList({ reasons }: { reasons: string[] }) {
  if (reasons.length === 0) return null;
  return (
    <div className="flex flex-col gap-1 text-sm">
      <p aria-hidden className="text-muted-foreground">
        Why this creator
      </p>
      <ul aria-label="Why this creator" className="flex flex-col gap-0.5">
        {reasons.map((reason) => (
          <li key={reason} className="text-foreground">
            {reason}
          </li>
        ))}
      </ul>
    </div>
  );
}
