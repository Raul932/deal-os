const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in shapes while the own brands and roster load. */
export function IntakeSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading the intake" className="flex max-w-3xl flex-col gap-6">
      <div className={`${block} h-40 w-full rounded-xl`} />
      <div className={`${block} h-11 w-full rounded-lg`} />
      <div className="flex gap-2">
        {Array.from({ length: 3 }, (_, i) => (
          <div key={i} className={`${block} h-11 w-28 rounded-full`} />
        ))}
      </div>
      <div className="grid gap-6 sm:grid-cols-2">
        <div className={`${block} h-11 rounded-lg`} />
        <div className={`${block} h-11 rounded-lg`} />
      </div>
    </div>
  );
}
