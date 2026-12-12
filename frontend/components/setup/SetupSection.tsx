import type { ReactNode } from "react";

/** A Setup list: heading with its count, then rows or the empty line. */
export function SetupSection({
  title,
  count,
  empty,
  before,
  children,
}: {
  title: string;
  count: number;
  /** Shown instead of the rows when `count` is 0. */
  empty: string;
  /** Above the rows, like an add form. */
  before?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="flex flex-col gap-4">
      <h2 className="flex items-baseline gap-2 text-lg font-semibold">
        {title}{" "}
        <span className="text-base font-normal text-muted-foreground tabular-nums">{count}</span>
      </h2>
      {before}
      {count === 0 ? (
        <p className="rounded-xl border border-dashed border-border p-4 text-sm text-muted-foreground">
          {empty}
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border">{children}</ul>
      )}
    </section>
  );
}

/** One row of a Setup list. */
export const ROW = "flex min-h-14 items-center justify-between gap-4 px-4 py-2";
