import { PrintButton } from "@/components/share/PrintButton";
import { FORMAT_LABEL } from "@/lib/deliverables";
import { formatEur, toCents } from "@/lib/pricing";
import { TIER_NAME, sheetDateTime } from "@/lib/share";
import type { components } from "@/lib/types";

export type ContractDraft = components["schemas"]["ContractDraft"];

const TH = "px-2 py-2 text-left text-xs font-medium text-muted-foreground";
const TD = "px-2 py-3 align-top";
const PRICE = "px-2 py-3 text-right align-top whitespace-nowrap tabular-nums";
const BLANK = "Company details: ______________________";

const eur = (x: number) => formatEur(toCents(x));

/** "Accepted on the client link by Maria Enache on 12 Dec 2026, 15:20 (creators only)." */
export function acceptanceLine(draft: Pick<ContractDraft, "answer">): string {
  const answer = draft.answer;
  if (!answer || answer.kind !== "accepted") return "Not accepted yet.";
  const tier = answer.tier ? ` (${TIER_NAME[answer.tier].toLowerCase()})` : "";
  return `Accepted on the client link by ${answer.name} on ${sheetDateTime(answer.at)}${tier}.`;
}

/**
 * The contract draft of a deal (#131), printable: "Draft, not signed", the provider and the brand
 * with blank company details, the creators with their deliverables and one price each, the total
 * (the deal page's), the terms, the timeline, the mandatory messages, the acceptance and two
 * signature lines. No row is cut across a page. No e-signature.
 */
export function ContractSheet({ draft }: { draft: ContractDraft }) {
  const extras = draft.extras ?? [];
  const messages = draft.mandatory_messages ?? [];
  const terms = draft.term_lines ?? [];

  return (
    <article
      aria-labelledby="contract-title"
      className="mx-auto flex w-full max-w-3xl flex-col gap-6 rounded-lg border border-border bg-card p-6 text-sm shadow-sm sm:p-10 print:max-w-none print:rounded-none print:border-0 print:p-0 print:shadow-none"
    >
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <p className="w-fit rounded-md border-2 border-severity-hard px-2.5 py-0.5 font-semibold tracking-wide text-severity-hard">
            DRAFT, NOT SIGNED
          </p>
          <h1 id="contract-title" className="mt-2 text-2xl font-semibold tracking-tight">
            Sponsorship agreement
          </h1>
          <p className="text-muted-foreground">
            Offer #{draft.offer_id} · built from the offer saved on {sheetDateTime(draft.saved_at)}
          </p>
        </div>
        <PrintButton />
      </header>

      <div className="keep-together grid gap-6 sm:grid-cols-2">
        <div>
          <p className="text-xs text-muted-foreground">Provider</p>
          <p className="font-medium">{draft.organization}</p>
          <p className="text-muted-foreground">{BLANK}</p>
        </div>
        <div>
          <p className="text-xs text-muted-foreground">Brand</p>
          <p className="font-medium">{draft.brand}</p>
          <p className="text-muted-foreground">{BLANK}</p>
        </div>
      </div>

      <section aria-labelledby="contract-creators" className="flex flex-col gap-2">
        <h2 id="contract-creators" className="text-base font-semibold">
          1. Creators and deliverables
        </h2>
        <table className="w-full border-collapse">
          <thead>
            <tr className="border-b border-border">
              <th scope="col" className={TH}>
                Creator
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
            {draft.creators.length === 0 ? (
              <tr className="keep-together border-b border-border">
                <td colSpan={3} className={`${TD} text-muted-foreground`}>
                  No creators in this offer.
                </td>
              </tr>
            ) : (
              draft.creators.map((creator, i) => (
                <tr key={`${creator.name}-${i}`} className="keep-together border-b border-border">
                  <td className={`${TD} font-medium`}>{creator.name}</td>
                  <td className={TD}>
                    {creator.deliverables.length === 0 ? (
                      <p>1 × {FORMAT_LABEL.package}</p>
                    ) : (
                      creator.deliverables.map((d) => (
                        <p key={d.format}>
                          {d.quantity} × {FORMAT_LABEL[d.format]}
                        </p>
                      ))
                    )}
                  </td>
                  <td className={PRICE}>{eur(creator.price_eur)}</td>
                </tr>
              ))
            )}
            {extras.map((extra, i) => (
              <tr key={`extra-${i}`} className="keep-together border-b border-border">
                <td className={TD} colSpan={2}>
                  <p className="font-medium">{extra.label}</p>
                  {extra.detail ? <p className="text-xs text-muted-foreground">{extra.detail}</p> : null}
                </td>
                <td className={PRICE}>{eur(extra.price_eur)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="keep-together">
              <th scope="row" colSpan={2} className="px-2 py-3 text-left text-base font-semibold">
                Total
              </th>
              <td className="px-2 py-3 text-right text-base font-semibold whitespace-nowrap tabular-nums">
                {eur(draft.total_eur)}
              </td>
            </tr>
          </tfoot>
        </table>
        {extras.length > 0 && (
          <p className="text-xs text-muted-foreground">
            The client accepted the creators and the Tier 2 extras: the Vault slots and owned events are listed with
            them.
          </p>
        )}
      </section>

      <section aria-labelledby="contract-terms" className="keep-together flex flex-col gap-1.5">
        <h2 id="contract-terms" className="text-base font-semibold">
          2. Terms
        </h2>
        {draft.exclusivity_line ? <p>{draft.exclusivity_line}</p> : null}
        {terms.length > 0 ? (
          <ul className="flex flex-col gap-1">
            {terms.map((t) => (
              <li key={t.label} className="tabular-nums">
                {t.label} × {t.factor}, included in the prices
              </li>
            ))}
          </ul>
        ) : null}
        {!draft.exclusivity_line && terms.length === 0 ? (
          <p className="text-muted-foreground">No terms set.</p>
        ) : null}
      </section>

      <div className="keep-together grid gap-6 sm:grid-cols-2">
        <section aria-labelledby="contract-timeline" className="flex flex-col gap-1.5">
          <h2 id="contract-timeline" className="text-base font-semibold">
            3. Timeline
          </h2>
          <p className={draft.timeline ? undefined : "text-muted-foreground"}>{draft.timeline ?? "Not set in the brief."}</p>
        </section>
        <section aria-labelledby="contract-messages" className="flex flex-col gap-1.5">
          <h2 id="contract-messages" className="text-base font-semibold">
            4. Mandatory messages
          </h2>
          {messages.length === 0 ? (
            <p className="text-muted-foreground">None in the brief.</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {messages.map((m) => (
                <li key={m}>“{m}”</li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section aria-labelledby="contract-acceptance" className="keep-together flex flex-col gap-1.5">
        <h2 id="contract-acceptance" className="text-base font-semibold">
          5. Acceptance
        </h2>
        <p>{acceptanceLine(draft)}</p>
        {draft.answer?.kind === "accepted" && draft.answer.note ? (
          <p className="text-muted-foreground">“{draft.answer.note}”</p>
        ) : null}
      </section>

      <div className="keep-together mt-4 grid gap-12 sm:grid-cols-2 print:grid-cols-2">
        <div className="border-t border-foreground pt-1.5">
          <p className="text-xs text-muted-foreground">For {draft.organization} · name, date, signature</p>
        </div>
        <div className="border-t border-foreground pt-1.5">
          <p className="text-xs text-muted-foreground">For {draft.brand} · name, date, signature</p>
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        Draft, not signed. Generated by DealSeek from the saved offer; no e-signature.
      </p>
    </article>
  );
}
