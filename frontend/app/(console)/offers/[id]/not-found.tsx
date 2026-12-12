import Link from "next/link";
import { ChevronLeft } from "lucide-react";

export default function NotFound() {
  return (
    <section className="flex flex-col gap-4">
      <Link
        href="/deal-room"
        className="inline-flex min-h-11 w-fit items-center gap-1 rounded-lg pr-2 text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <ChevronLeft aria-hidden className="size-4" />
        Deal Room
      </Link>
      <h1 className="text-2xl font-semibold tracking-tight">Offer not found</h1>
      <p className="text-sm text-muted-foreground">
        This offer doesn&apos;t exist in this organization, or the link is wrong.
      </p>
    </section>
  );
}
