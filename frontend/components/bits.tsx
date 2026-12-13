"use client";

// Shared page parts of the Studio console look, ported class for class from the v0 export
// (`components/deal/bits.tsx`) so the screen PRs reuse them instead of each adding their own.

import { Radio } from "@base-ui/react/radio";
import { RadioGroup } from "@base-ui/react/radio-group";
import { Calculator } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

export function PageHeader({
  eyebrow,
  title,
  lede,
  actions,
}: {
  eyebrow: string;
  title: string;
  lede: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <header className="flex flex-col gap-4 border-b border-border pb-6 md:flex-row md:items-end md:justify-between">
      <div className="flex max-w-2xl flex-col gap-2">
        <p className="num text-xs tracking-widest text-primary uppercase">{eyebrow}</p>
        <h1 className="text-3xl font-semibold tracking-tight text-balance md:text-4xl">{title}</h1>
        <p className="leading-relaxed text-pretty text-muted-foreground">{lede}</p>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

/** The page's centred column: `6xl` for Deal Room and Setup, `7xl` elsewhere. */
export function PageContainer({
  size = "7xl",
  children,
}: {
  size?: "6xl" | "7xl";
  children: React.ReactNode;
}) {
  return (
    <div className={cn("mx-auto flex flex-col gap-8", size === "6xl" ? "max-w-6xl" : "max-w-7xl")}>
      {children}
    </div>
  );
}

export function SectionTitle({
  children,
  count,
  right,
}: {
  children: React.ReactNode;
  count?: number | string;
  right?: React.ReactNode;
}) {
  return (
    <div className="flex items-center justify-between gap-3">
      <h2 className="flex items-baseline gap-2 text-lg font-semibold tracking-tight">
        {children}
        {count !== undefined && (
          <span className="num text-sm font-normal text-muted-foreground">· {count}</span>
        )}
      </h2>
      {right}
    </div>
  );
}

export function Calc({
  lines,
  result,
  label = "Show calculation",
  className,
}: {
  lines: string[];
  result: string;
  label?: string;
  className?: string;
}) {
  return (
    <Popover>
      <PopoverTrigger
        className={cn(
          "inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs text-muted-foreground transition hover:bg-muted hover:text-foreground",
          className,
        )}
        aria-label={label}
      >
        <Calculator className="size-3.5" aria-hidden />
        <span className="sr-only md:not-sr-only">How</span>
      </PopoverTrigger>
      <PopoverContent className="w-72">
        <p className="mb-2 text-xs text-muted-foreground">{label}</p>
        <ol className="num flex flex-col gap-1 text-xs">
          {lines.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ol>
        <div className="num mt-3 flex justify-between border-t border-border pt-2 text-sm font-medium">
          <span>=</span>
          <span>{result}</span>
        </div>
      </PopoverContent>
    </Popover>
  );
}

export function Estimate({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-baseline gap-1">
      <span className="num">~{children}</span>
      <span className="text-[11px] text-muted-foreground italic">(estimate)</span>
    </span>
  );
}

export type PillTone = "muted" | "primary" | "clean" | "warn" | "block";

const PILL_TONES: Record<PillTone, string> = {
  muted: "bg-muted text-muted-foreground",
  primary: "bg-primary/12 text-[var(--pill-primary,var(--primary))]",
  clean: "bg-clean/12 text-clean",
  warn: "bg-warn/12 text-warn",
  block: "bg-block/12 text-[var(--pill-block,var(--severity-hard))]",
};

export function Pill({
  children,
  tone = "muted",
  className,
}: {
  children: React.ReactNode;
  tone?: PillTone;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium",
        PILL_TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export function Segmented<T extends string>({
  value,
  onChange,
  options,
  label,
  size = "md",
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: React.ReactNode }[];
  label: string;
  size?: "sm" | "md";
}) {
  return (
    // Base UI's radio group: one tab stop (roving) and the arrow keys; Home and End added here.
    <RadioGroup
      aria-label={label}
      value={value}
      onValueChange={(v) => onChange(v as T)}
      onKeyDown={(e) => {
        if (e.key !== "Home" && e.key !== "End") return;
        const target = e.key === "Home" ? options[0] : options[options.length - 1];
        if (!target) return;
        e.preventDefault();
        onChange(target.value);
        const radios = e.currentTarget.querySelectorAll<HTMLElement>('[role="radio"]');
        radios[e.key === "Home" ? 0 : radios.length - 1]?.focus();
      }}
      className="inline-flex flex-wrap gap-1 rounded-lg bg-muted p-1"
    >
      {options.map((o) => (
        <Radio.Root
          key={o.value}
          value={o.value}
          nativeButton
          render={<button type="button" />}
          className={cn(
            "rounded-md font-medium transition",
            size === "sm" ? "px-2.5 py-1 text-xs" : "px-3 py-1.5 text-sm",
            value === o.value
              ? "bg-surface-2 text-foreground shadow-sm ring-1 ring-border"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {o.label}
        </Radio.Root>
      ))}
    </RadioGroup>
  );
}

const METER_TONES = {
  primary: "bg-primary",
  clean: "bg-clean",
  warn: "bg-warn",
  block: "bg-block",
} as const;

export function Meter({
  value,
  tone = "primary",
  className,
}: {
  value: number;
  tone?: keyof typeof METER_TONES;
  className?: string;
}) {
  return (
    <div className={cn("h-1.5 overflow-hidden rounded-full bg-muted", className)}>
      <div
        className={cn("h-full rounded-full transition-all duration-700", METER_TONES[tone])}
        style={{ width: `${Math.max(0, Math.min(100, value))}%` }}
      />
    </div>
  );
}

export function Stat({
  label,
  value,
  sub,
}: {
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="num text-sm font-medium">{value}</span>
      {sub && <span className="text-xs text-muted-foreground">{sub}</span>}
    </div>
  );
}

export function Panel({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("rounded-xl border border-border bg-card", className)}>{children}</section>
  );
}
