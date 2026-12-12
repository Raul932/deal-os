const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in tiles and cards while the Vault loads. No numbers, no names. */
export function VaultSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading the Vault" className="flex flex-col gap-5">
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className={`${block} h-20 rounded-xl`} />
        ))}
      </div>
      <div className="flex items-end justify-between gap-3 border-b border-border pb-1">
        <div className={`${block} h-8 w-full max-w-md`} />
        <div className={`${block} h-10 w-32 rounded-lg`} />
      </div>
      <div className={`${block} h-9 w-full max-w-xl`} />
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="grid grid-cols-[repeat(auto-fill,minmax(12.5rem,1fr))] gap-2.5 rounded-xl border border-border p-3">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className={`${block} h-52 rounded-lg`} />
          ))}
        </div>
        <div className={`${block} h-96 rounded-xl`} />
      </div>
    </div>
  );
}
