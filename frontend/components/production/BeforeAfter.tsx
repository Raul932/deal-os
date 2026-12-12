import { diffWords, type SceneRewrite } from "@/lib/production";

/** The scene's lines next to a subtle and a hero rewrite, changed words marked. */
export function BeforeAfter({ rewrite }: { rewrite: SceneRewrite }) {
  const columns = [
    { title: "Original", lines: rewrite.original_lines, diff: false },
    { title: "Subtle", lines: rewrite.subtle_lines, diff: true },
    { title: "Hero", lines: rewrite.hero_lines, diff: true },
  ];
  return (
    <section aria-label="Before / After" className="flex flex-col gap-3">
      <h4 className="text-sm font-semibold">Before / After</h4>
      <div className="grid gap-3 md:grid-cols-3">
        {columns.map((col) => (
          <div key={col.title} className="flex flex-col gap-2 rounded-lg border border-border p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              {col.title}
            </p>
            {col.lines.map((line, i) => (
              <p key={i} className="text-sm leading-relaxed">
                {col.diff
                  ? diffWords(rewrite.original_lines[i] ?? "", line).map((t, j) =>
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
