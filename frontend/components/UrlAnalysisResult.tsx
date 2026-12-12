"use client";

import { useId } from "react";
import { ExternalLink, PlayCircle, TriangleAlert } from "lucide-react";

import { EvidenceButton } from "@/components/EvidenceButton";
import {
  brandRows,
  formatSecond,
  transcriptExcerpt,
  videoAt,
  type BrandRow,
  type UrlAnalysis,
  type VisualDetection,
} from "@/lib/analyze-url";
import { SEVERITY_META } from "@/lib/exposure";
import { cn } from "@/lib/utils";

const PLATFORM_LABEL: Record<UrlAnalysis["platform"], string> = {
  youtube: "YouTube",
  tiktok: "TikTok",
  instagram: "Instagram",
};

const KIND_LABEL: Record<VisualDetection["kind"], string> = {
  logo: "Logo",
  product: "Product",
  text: "On-screen text",
  risk: "Risk",
};

/** Contact sheets are a 3×3 grid; `tile_index` is 0–8, row-major. */
const TILES = 9;

const HARD_CHIP = "border-severity-hard/30 bg-severity-hard/15 text-severity-hard";

const LINK =
  "inline-flex min-h-11 items-center gap-1.5 rounded-lg text-sm font-medium text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50";

/** What the Live URL Analyzer found in one post. */
export function UrlAnalysisResult({
  analysis,
  elapsedSec,
  notes = [],
}: {
  analysis: UrlAnalysis;
  elapsedSec: number | null;
  /** Checks that failed or did not run (see `incompleteNotes`). */
  notes?: string[];
}) {
  const rows = brandRows(analysis);
  const excerpt = transcriptExcerpt(analysis.transcript, analysis.audio_mentions);

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-full border border-border px-2.5 py-0.5 text-xs font-medium">
            {PLATFORM_LABEL[analysis.platform]}
          </span>
          {elapsedSec != null && (
            <span className="text-xs text-muted-foreground tabular-nums">{`Analyzed in ${elapsedSec} s`}</span>
          )}
        </div>
        <p className="text-base font-semibold break-words">{analysis.title ?? analysis.url}</p>
        <a href={analysis.url} target="_blank" rel="noopener noreferrer" className={cn(LINK, "w-fit")}>
          Open original
          <ExternalLink aria-hidden className="size-4" />
        </a>
      </header>

      {notes.length > 0 && (
        <div role="status" className="flex flex-col gap-1 rounded-xl border border-severity-soft/40 bg-severity-soft/10 p-3 text-sm">
          <p className="flex items-center gap-2 font-semibold">
            <TriangleAlert aria-hidden className="size-4" />
            Partial result: some checks did not complete
          </p>
          <ul className="list-disc pl-6">
            {notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </div>
      )}

      <Section title="Detected brands">
        {rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {notes.length > 0
              ? "No brands found in the checks that ran. The video is not cleared: some checks did not complete."
              : "No brands detected in this video."}
          </p>
        ) : (
          <ul aria-label="Detected brands" className="flex flex-col gap-3">
            {rows.map((row) => (
              <BrandCard key={row.brand} row={row} url={analysis.url} />
            ))}
          </ul>
        )}
      </Section>

      {excerpt.length > 0 && (
        <Section title="Transcript excerpt">
          <ol className="flex flex-col gap-1">
            {excerpt.map((line) => (
              <li
                key={line.start_sec}
                data-mention={line.mention}
                className={cn(
                  "flex items-start gap-3 rounded-lg px-2 text-sm",
                  line.mention && "bg-severity-soft/10",
                )}
              >
                <a
                  href={videoAt(analysis.url, line.start_sec)}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`Open the video at ${formatSecond(line.start_sec)}`}
                  className={cn(LINK, "shrink-0 tabular-nums")}
                >
                  {formatSecond(line.start_sec)}
                </a>
                <span className={cn("py-3", line.mention && "font-medium")}>{line.text}</span>
              </li>
            ))}
          </ol>
        </Section>
      )}

      {analysis.contact_sheet_url && (
        <Section title="Contact sheet">
          <ContactSheet src={analysis.contact_sheet_url} detections={analysis.visual_detections} />
        </Section>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <h3 id={id} className="text-sm font-semibold">
        {title}
      </h3>
      {children}
    </section>
  );
}

function BrandCard({ row, url }: { row: BrandRow; url: string }) {
  const firstMention = row.mentions[0];
  return (
    <li className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-semibold">{row.brand}</span>
        <span className="text-sm text-muted-foreground tabular-nums">{`${Math.round(row.confidence * 100)}%`}</span>
      </div>

      <ul aria-label={`${row.brand} sources`} className="flex flex-wrap gap-2 text-xs">
        {(row.mentions.length > 0 || row.sponsored) && (
          <li
            className={cn(
              "rounded-full border px-2.5 py-1 font-medium",
              row.sponsored ? "border-severity-soft/60 text-severity-soft" : "border-border",
            )}
          >
            {row.sponsored ? "Sponsored" : "Mentioned"}
          </li>
        )}
        {row.textDetections.map((t, i) => (
          <li key={`t${i}`} className="rounded-full border border-border px-2.5 py-1">
            {`Paid in the text: ${t.matched_text}`}
          </li>
        ))}
        {row.mentions.map((m, i) => (
          <li key={`m${i}`} className="rounded-full border border-border px-2.5 py-1 tabular-nums">
            {`Heard at ${formatSecond(m.timestamp_sec)}`}
          </li>
        ))}
        {row.detections.map((d, i) => (
          <li
            key={`d${i}`}
            data-risk={d.kind === "risk" || undefined}
            className={cn(
              "rounded-full border px-2.5 py-1",
              d.kind === "risk" ? `inline-flex items-center gap-1.5 font-medium ${HARD_CHIP}` : "border-border",
            )}
          >
            {d.kind === "risk" && <RiskIcon />}
            {`Tile ${d.tile_index + 1} · ${KIND_LABEL[d.kind]}`}
          </li>
        ))}
      </ul>
      {row.exposure?.exposure_type === "safety_risk" && (
        <p className={cn("flex w-fit items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium", HARD_CHIP)}>
          <RiskIcon />
          {SEVERITY_META.hard_block.label}
        </p>
      )}

      {firstMention && <p className="text-sm italic">{`“${firstMention.quote}”`}</p>}

      {row.exposure ? (
        <div>
          <EvidenceButton exposure={row.exposure} label="Detected in this video" />
        </div>
      ) : firstMention ? (
        <a
          href={videoAt(url, firstMention.timestamp_sec)}
          target="_blank"
          rel="noopener noreferrer"
          className={cn(LINK, "w-fit")}
        >
          <PlayCircle aria-hidden className="size-4" />
          {`Watch at ${formatSecond(firstMention.timestamp_sec)}`}
        </a>
      ) : null}
    </li>
  );
}

function RiskIcon() {
  const Icon = SEVERITY_META.hard_block.icon;
  return <Icon aria-hidden className="size-3.5" />;
}

function ContactSheet({ src, detections }: { src: string; detections: VisualDetection[] }) {
  const byTile = new Map<number, string[]>();
  for (const d of detections) {
    if (!Number.isInteger(d.tile_index) || d.tile_index < 0 || d.tile_index >= TILES) continue;
    const brands = byTile.get(d.tile_index) ?? [];
    if (!brands.includes(d.brand)) brands.push(d.brand);
    byTile.set(d.tile_index, brands);
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="relative overflow-hidden rounded-lg bg-black">
        {/* Sheets come from arbitrary hosts; next/image would need each one allow-listed. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={src} alt="Contact sheet of the video" className="block w-full" />
        <div className="pointer-events-none absolute inset-0 grid grid-cols-3 grid-rows-3">
          {Array.from({ length: TILES }, (_, i) => {
            const brands = byTile.get(i);
            return brands ? (
              <span
                key={i}
                role="img"
                aria-label={`Tile ${i + 1}: ${brands.join(", ")}`}
                className="relative shadow-[inset_0_0_0_2px_var(--severity-soft),inset_0_0_0_4px_rgb(0_0_0/0.65)]"
              >
                <span
                  aria-hidden
                  className="absolute top-1 right-1 rounded-full bg-severity-soft px-1.5 text-xs font-semibold text-black"
                >
                  {i + 1}
                </span>
              </span>
            ) : (
              <span key={i} aria-hidden />
            );
          })}
        </div>
      </div>
      {detections.length > 0 && (
        <ul className="flex flex-col gap-1 text-sm">
          {detections.map((d, i) => (
            <li key={i}>{`Tile ${d.tile_index + 1} · ${KIND_LABEL[d.kind]} · ${d.description}`}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
