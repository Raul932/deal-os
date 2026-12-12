import { diffLines, type SceneRewrite } from "@/lib/production";

/**
 * The scene's lines next to a subtle and a hero rewrite, changed words marked. `stacked` keeps
 * the three one under the other, for a narrow panel.
 */
export function BeforeAfter({ rewrite, stacked = false }: { rewrite: SceneRewrite; stacked?: boolean }) {
  const columns = [
    { title: "Original", lines: rewrite.original_lines, diff: false },
    { title: "Subtle", lines: rewrite.subtle_lines, diff: true },
    { title: "Hero", lines: rewrite.hero_lines, diff: true },
  ];
  const diffs = columns.map((col) =>
    col.diff ? diffLines(rewrite.original_lines, col.lines) : null,
  );
  return (
    <section aria-label="Before / After" className="flex flex-col gap-3">
      <h5 className="text-sm font-semibold">Before / After</h5>
      <div className={stacked ? "grid gap-3" : "grid gap-3 md:grid-cols-3"}>
        {columns.map((col, c) => (
          <div key={col.title} className="flex flex-col gap-2 rounded-lg border border-border p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              {col.title}
            </p>
            {col.lines.map((line, i) => (
              <p key={i} className="text-sm leading-relaxed">
                {diffs[c]
                  ? diffs[c][i]!.map((t, j) =>
                      t.changed ? (
                        <mark key={j} className="rounded bg-severity-clean/25 px-0.5 text-foreground">
                          {t.text}
                        </mark>
                      ) : (
                        t.text
                      ),
                    )
                  : line}
              </p>
            ))}
          </div>
        ))}
      </div>
    </section>
  );
}
