import { categoryLabel } from "@/lib/creator-pricing";
import { formatViews } from "@/lib/creators";
import { packageLine } from "@/lib/deliverables";
import { formatEur, toCents } from "@/lib/pricing";
import {
  audienceLine,
  conceptNote,
  cooldownLine,
  sheetDate,
  targetLine,
  type SharedOffer,
} from "@/lib/share";
import { ReachFigures } from "@/components/offer/ReachFigures";
import { RoleChip } from "@/components/offer/RoleChip";
import { STAGE_LABEL, servesStage } from "@/lib/funnel";
import { PrintButton } from "./PrintButton";

const TH = "px-2 py-2 text-left text-xs font-medium text-muted-foreground";
const TD = "px-2 py-3 align-top";
const PRICE = "px-2 py-3 text-right align-top whitespace-nowrap tabular-nums";

const eur = (x: number) => formatEur(toCents(x));

/**
 * The offer as the client reads it and prints it: the included creators with their audience,
 * deliverables (the first concept under them) and price, the Tier 1 total with the projected views
 * and offer CPM (#131), the deal terms in the
 * prices when any is set (#131), the Tier 2 extras when there are any, and the
 * brand-safety line. Each line carries its funnel role chip, marked when it serves the brief's
 * stage (#131). Under each creator, the tracked link and the promo code when the deal has them
 * (#131). No scores, findings, bench or blocked creators: the backend sends none.
 */
export function SharedOfferSheet({ offer, autoPrint = false }: { offer: SharedOffer; autoPrint?: boolean }) {
  const target = targetLine(offer);
  const cooldown = cooldownLine(offer);
  const hasTier2 = offer.slots.length > 0 || offer.internal_assets.length > 0;
  const terms = offer.term_lines ?? [];
  const about = [categoryLabel(offer.category), offer.timeline, target].filter(Boolean).join(" · ");
  const stage = offer.objective_stage ?? null;

  return (
    <article
      aria-labelledby="sheet-title"
      className="mx-auto flex w-full max-w-3xl flex-col gap-6 rounded-lg border border-border bg-card p-6 text-sm shadow-sm sm:p-10 print:max-w-none print:rounded-none print:border-0 print:p-0 print:shadow-none"
    >
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <p className="text-xs text-muted-foreground">
            {offer.organization} · {sheetDate(offer.created_at)}
          </p>
          <h1 id="sheet-title" className="text-2xl font-semibold tracking-tight text-balance">
            Offer for {offer.brand}
          </h1>
          {about ? <p className="text-muted-foreground">{about}</p> : null}
        </div>
        <PrintButton auto={autoPrint} />
      </header>

      {offer.objectives.length > 0 && (
        <p className="keep-together">
          <span className="text-muted-foreground">Objectives: </span>
          {offer.objectives.join("; ")}
        </p>
      )}

      {stage ? (
        <p className="keep-together">
          <span className="text-muted-foreground">Funnel stage: </span>
          {STAGE_LABEL[stage]}
        </p>
      ) : null}

      <section aria-labelledby="tier1-title" className="flex flex-col gap-2">
        <h2 id="tier1-title" className="text-base font-semibold">
          Creators
        </h2>
        <table className="w-full border-collapse">
          <thead>
            <tr className="border-b border-border">
              <th scope="col" className={TH}>
                Creator
              </th>
              <th scope="col" className={TH}>
                Audience
              </th>
              <th scope="col" className={TH}>
                Deliverables
              </th>
              <th scope="col" className={`${TH} text-right`}>
                Price
              </th>
            </tr>
          </thead>
          <tbody>
            {offer.creators.length === 0 ? (
              <tr className="border-b border-border">
                <td colSpan={4} className={`${TD} text-muted-foreground`}>
                  No creators in this offer yet.
                </td>
              </tr>
            ) : (
              offer.creators.map((creator, i) => {
                const audience = audienceLine(creator.audience);
                const [concept] = creator.concepts;
                const note = conceptNote(creator.concepts);
                return (
                  // The client view carries no creator id; the order never changes on the page.
                  <tr key={`${creator.name}-${i}`} className="keep-together border-b border-border">
                    <td className={TD}>
                      <p className="font-medium">{creator.name}</p>
                      {creator.entity_name ? (
                        <p className="text-xs text-muted-foreground">{creator.entity_name}</p>
                      ) : null}
                      <RoleChip role={creator.role} serves={servesStage(creator.role, stage)} className="mt-1" />
                      {creator.link ? (
                        <p className="mt-2 text-xs break-all">
                          <span className="text-muted-foreground">Tracked link: </span>
                          {creator.link}
                        </p>
                      ) : null}
                      {creator.code ? (
                        <p className="mt-1 text-xs">
                          <span className="text-muted-foreground">Promo code: </span>
                          <span className="font-mono">{creator.code}</span>
                        </p>
                      ) : null}
                    </td>
                    <td className={TD}>
                      <p className="tabular-nums">{formatViews(creator.median_views_10)} median views</p>
                      {audience ? <p className="text-xs text-muted-foreground">{audience}</p> : null}
                    </td>
                    <td className={TD}>
                      <p>{packageLine(creator.deliverables ?? []) || "1 × Standard package"}</p>
                      {concept ? (
                        <p className="text-xs text-muted-foreground">
                          {concept.title}
                          {note ? ` · ${note}` : null}
                        </p>
                      ) : (
                        <p className="text-xs text-muted-foreground">Concept on request</p>
                      )}
                    </td>
                    <td className={PRICE}>{eur(creator.price_eur)}</td>
                  </tr>
                );
              })
            )}
          </tbody>
          <tfoot>
            <tr className="keep-together">
              <th scope="row" colSpan={3} className="px-2 py-3 text-left text-base font-semibold">
                Total, Tier 1
              </th>
              <td className="px-2 py-3 text-right text-base font-semibold whitespace-nowrap tabular-nums">
                {eur(offer.tier1_total_eur)}
              </td>
            </tr>
          </tfoot>
        </table>
        <ReachFigures
          projectedViews={offer.projected_views ?? 0}
          cpmCents={offer.cpm_eur == null ? null : toCents(offer.cpm_eur)}
          className="keep-together max-w-sm self-end"
        />
      </section>

      {terms.length > 0 && (
        <section aria-labelledby="terms-title" className="keep-together flex flex-col gap-2">
          <h2 id="terms-title" className="text-base font-semibold">
            Terms included in the prices
          </h2>
          <ul className="flex flex-col gap-1">
            {terms.map((t) => (
              <li key={t.label} className="tabular-nums">
                {t.label} × {t.factor}
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted-foreground">
            Each term multiplies every creator&apos;s price. Slots and events are not surcharged.
          </p>
        </section>
      )}

      {hasTier2 && (
        <section aria-labelledby="tier2-title" className="flex flex-col gap-2">
          <h2 id="tier2-title" className="text-base font-semibold">
            Tier 2 extras
          </h2>
          <table className="w-full border-collapse">
            <thead>
              <tr className="border-b border-border">
                <th scope="col" className={TH}>
                  Placement
                </th>
                <th scope="col" className={`${TH} text-right`}>
                  Price
                </th>
              </tr>
            </thead>
            <tbody>
              {offer.slots.map((slot, i) => (
                <tr key={`slot-${i}`} className="keep-together border-b border-border">
                  <td className={TD}>
                    <div className="flex gap-3">
                      {slot.preview_url ? (
                        // eslint-disable-next-line @next/next/no-img-element -- remote preview, any host
                        <img
                          src={slot.preview_url}
                          alt={`${offer.brand} concept preview`}
                          className="aspect-video w-28 shrink-0 rounded-md bg-muted object-cover"
                        />
                      ) : null}
                      <div className="flex min-w-0 flex-col">
                        <p className="font-medium">
                          {slot.production_title} · scene {slot.scene_number}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          {slot.scene_heading}
                          {slot.integration_level ? ` · ${slot.integration_level} placement` : ""}
                        </p>
                        <RoleChip role={slot.role} serves={servesStage(slot.role, stage)} className="mt-1" />
                      </div>
                    </div>
                  </td>
                  <td className={PRICE}>{eur(slot.value_eur)}</td>
                </tr>
              ))}
              {offer.internal_assets.map((asset) => (
                <tr key={asset.id} className="keep-together border-b border-border">
                  <td className={TD}>
                    <p className="font-medium">{asset.name}</p>
                    {asset.description ? (
                      <p className="text-xs text-muted-foreground">{asset.description}</p>
                    ) : null}
                    <RoleChip role={asset.role} serves={servesStage(asset.role, stage)} className="mt-1" />
                  </td>
                  <td className={PRICE}>{eur(asset.price_eur)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="keep-together">
                <th scope="row" className="px-2 py-3 text-left text-base font-semibold">
                  Total with Tier 2
                </th>
                <td className="px-2 py-3 text-right text-base font-semibold whitespace-nowrap tabular-nums">
                  {eur(offer.tier2_total_eur)}
                </td>
              </tr>
            </tfoot>
          </table>
        </section>
      )}

      {cooldown ? <p className="keep-together text-xs text-muted-foreground">{cooldown}</p> : null}
    </article>
  );
}
