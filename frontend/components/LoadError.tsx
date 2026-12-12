"use client";

import { useRouter } from "next/navigation";
import { CircleAlert, RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";

/** A page's data could not be loaded. Shows why, never stand-in data, and offers a retry. */
export function LoadError({ message }: { message: string }) {
  const router = useRouter();
  return (
    <div
      role="alert"
      className="flex max-w-xl flex-col items-start gap-4 rounded-xl border border-border bg-card p-6"
    >
      <p className="flex items-center gap-2 font-medium">
        <CircleAlert aria-hidden className="size-5 text-severity-hard" />
        {message}
      </p>
      <Button variant="outline" className="min-h-11 gap-2 px-4" onClick={() => router.refresh()}>
        <RotateCw aria-hidden className="size-4" />
        Retry
      </Button>
    </div>
  );
}
