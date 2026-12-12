const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in shapes while the production loads. No numbers, no names. */
export function ProductionSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading production" className="flex flex-col gap-6">
      <div className={`${block} h-7 w-64`} />
      <div className="flex flex-col gap-3 rounded-xl border border-border p-5">
        <div className={`${block} h-5 w-2/3`} />
        <div className={`${block} h-3 w-full rounded-full`} />
      </div>
      {Array.from({ length: 4 }, (_, i) => (
        <div key={i} className={`${block} h-14 w-full rounded-xl`} />
      ))}
    </div>
  );
}
