"use client";

import { Printer } from "lucide-react";
import { useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";

/**
 * Prints the client sheet. With `auto` ("Export PDF" opens the sheet with `?print=1`) it opens
 * the print dialog once, after the page has loaded so the previews are in the print.
 */
export function PrintButton({ auto = false }: { auto?: boolean }) {
  const printed = useRef(false);

  useEffect(() => {
    if (!auto || printed.current) return;
    const print = () => {
      if (printed.current) return;
      printed.current = true;
      window.print();
    };
    if (document.readyState === "complete") {
      print();
      return;
    }
    window.addEventListener("load", print, { once: true });
    return () => window.removeEventListener("load", print);
  }, [auto]);

  return (
    <Button variant="outline" className="no-print min-h-11 gap-2 px-4" onClick={() => window.print()}>
      <Printer aria-hidden className="size-4" />
      Print
    </Button>
  );
}
