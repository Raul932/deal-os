"use client";

import { Minus, Plus } from "lucide-react";
import { useId } from "react";

import {
  FORMAT_LABEL,
  mainFormat,
  packageLines,
  type DeliverableFormat,
  type PackageCreator,
  type Quantities,
} from "@/lib/deliverables";
import { formatEur, packageTotalCents } from "@/lib/pricing";

export interface DeliverablesEditorProps {
  creator: PackageCreator & { name: string };
  quantities: Quantities;
  /** The creator price in euros: one post in the main format. Each line is a share of it. */
  priceEur: number;
  onQuantity(format: DeliverableFormat, quantity: number): void;
  /** A Won deal (#131): the package shows and cannot change. */
  disabled?: boolean;
}

const STEP =
  "inline-flex size-11 items-center justify-center rounded-md border border-input bg-background outline-none transition-colors hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50";

/**
 * A creator's package on the offer card (#131): one row per format in it, with its share of the
 * price, − and + and (with more than one row) the line total, then "Add a deliverable" for the
 * formats not in it. Local
 * only: the card reprices through `pricing.ts`, Save sends the quantities. Nothing for a creator
 * with no formats (an offer saved before deliverables).
 */
export function DeliverablesEditor({
  creator,
  quantities,
  priceEur,
  onQuantity,
  disabled = false,
}: DeliverablesEditorProps) {
  const addId = useId();
  const formats = creator.formats ?? [];
  if (formats.length === 0) return null;
  const main = mainFormat(creator);
  const lines = packageLines(creator, quantities);
  const count = lines.reduce((sum, l) => sum + l.quantity, 0);
  const maxOf = (format: DeliverableFormat) => formats.find((f) => f.format === format)?.max_quantity ?? 0;
  const missing = formats.filter((f) => (quantities[f.format] ?? 0) === 0);

  return (
    <div role="group" aria-label={`Deliverables for ${creator.name}`} className="flex flex-col gap-2">
      <h3 className="text-sm font-medium">Deliverables</h3>
      <ul className="flex flex-col gap-2">
        {lines.map((line) => {
          const label = FORMAT_LABEL[line.format];
          return (
            <li key={line.format} className="flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm">{label}</p>
                <p className="text-xs text-muted-foreground tabular-nums">
                  {line.format === main ? "main format · full price" : `× ${line.share} of the price each`}
                </p>
              </div>
              <button
                type="button"
                aria-label={`One less ${label}`}
                disabled={disabled || count <= 1}
                onClick={() => onQuantity(line.format, line.quantity - 1)}
                className={STEP}
              >
                <Minus aria-hidden className="size-4" />
              </button>
              <span aria-label={`${label} quantity`} className="w-6 text-center text-sm tabular-nums">
                {line.quantity}
              </span>
              <button
                type="button"
                aria-label={`One more ${label}`}
                disabled={disabled || line.quantity >= maxOf(line.format)}
                onClick={() => onQuantity(line.format, line.quantity + 1)}
                className={STEP}
              >
                <Plus aria-hidden className="size-4" />
              </button>
              {/* One line costs the card's price: its total is shown once, on the card. */}
              {lines.length > 1 && (
                <span className="w-24 text-right text-sm tabular-nums">
                  {formatEur(packageTotalCents(priceEur, [line]))}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {missing.length > 0 && !disabled && (
        <div className="flex flex-col gap-1">
          <label htmlFor={addId} className="sr-only">
            Add a deliverable
          </label>
          <select
            id={addId}
            value=""
            onChange={(event) => {
              const format = event.target.value as DeliverableFormat;
              if (format) onQuantity(format, 1);
            }}
            className="h-11 rounded-md border border-input bg-background px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <option value="">Add a deliverable</option>
            {missing.map((f) => (
              <option key={f.format} value={f.format}>
                {FORMAT_LABEL[f.format]} · × {f.share}
              </option>
            ))}
          </select>
        </div>
      )}
    </div>
  );
}
