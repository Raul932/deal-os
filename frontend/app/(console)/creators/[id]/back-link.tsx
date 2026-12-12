import Link from "next/link";
import { ChevronLeft } from "lucide-react";

export function BackToCreators() {
  return (
    <Link
      href="/creators"
      className="inline-flex min-h-11 w-fit items-center gap-1 rounded-lg pr-2 text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <ChevronLeft aria-hidden className="size-4" />
      Creators
    </Link>
  );
}
