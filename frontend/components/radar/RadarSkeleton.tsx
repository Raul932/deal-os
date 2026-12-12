const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in shapes while the radar feed loads. No numbers, no names. */
export function RadarSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading Market Radar" className="grid gap-6 xl:grid-cols-2">
      {Array.from({ length: 2 }, (_, i) => (
        <div key={i} className="flex flex-col gap-4 rounded-xl border border-border bg-card p-5">
          <div className={`${block} h-6 w-40`} />
          <div className={`${block} h-4 w-64`} />
          <div className={`${block} h-12 w-full`} />
          <div className={`${block} h-24 w-full`} />
        </div>
      ))}
    </div>
  );
}
