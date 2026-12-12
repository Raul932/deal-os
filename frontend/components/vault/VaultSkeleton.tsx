const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in rows while the Vault loads. No numbers, no names. */
export function VaultSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading the Vault" className="flex flex-col gap-3 rounded-xl border border-border p-4">
      <div className={`${block} h-5 w-1/2`} />
      {Array.from({ length: 4 }, (_, i) => (
        <div key={i} className={`${block} h-10 w-full`} />
      ))}
    </div>
  );
}
