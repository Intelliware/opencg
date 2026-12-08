"use client";

import { ChevronRight, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { cn } from "@/lib/utils";

/**
 * Shown on every page while OPENCG__AUTH__MODE=none. It is one line at desktop
 * width, with the rest behind "Why?", and it cannot be dismissed: the warning
 * has to stay true for as long as the mode does.
 */
export function ModeBanner() {
  const [open, setOpen] = useState(false);
  return (
    <div
      role="status"
      className="mb-4 rounded-md border border-warning/40 bg-warning-subtle px-3 py-2 text-sm text-warning-fg"
    >
      <div className="flex items-center gap-2">
        <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden />
        <p className="min-w-0 flex-1">
          <strong className="font-medium">Unauthenticated mode — local use only.</strong>
        </p>
        <button
          type="button"
          onClick={() => setOpen((was) => !was)}
          aria-expanded={open}
          className="-my-1 flex shrink-0 items-center gap-0.5 rounded px-1 py-1 font-medium underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          Why?
          <ChevronRight className={cn("h-3.5 w-3.5 transition-transform", open && "rotate-90")} aria-hidden />
        </button>
      </div>
      {open ? (
        <p className="pt-2">
          Anyone who can reach this page can delete content and start ingestion runs. Set{" "}
          <code className="font-mono">OPENCG__AUTH__MODE=oidc</code> and sign in through your identity
          provider before exposing it. <Link
            href="/help"
            prefetch={false}
            className="rounded font-medium underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            Help and status
          </Link>{" "}
          shows the current mode and how to change it.
        </p>
      ) : null}
    </div>
  );
}
