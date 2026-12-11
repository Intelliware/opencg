import { SearchX } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { ErrorState } from "@/components/ErrorState";
import { OpenPaletteButton } from "@/components/OpenPaletteButton";
import { Button } from "@/components/ui/button";

export const metadata: Metadata = { title: "Not found" };

/**
 * An unknown path or a missing record, inside the shell. It also replaces
 * Next's built-in page, whose own style forced a white body in the dark theme.
 */
export default function NotFound() {
  return (
    <ErrorState
      icon={SearchX}
      tone="neutral"
      title="We couldn't find that page"
      description="It may have moved, or the record may have been removed. Go back to the overview, or search for what you need."
    >
      <Button asChild>
        <Link href="/">Overview</Link>
      </Button>
      <Button variant="outline" asChild>
        <Link href="/help">Help and status</Link>
      </Button>
      <OpenPaletteButton />
    </ErrorState>
  );
}
