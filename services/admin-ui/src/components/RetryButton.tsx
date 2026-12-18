"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { Button } from "@/components/ui/button";

/**
 * Fetches the page's server data again without a full reload: the cards whose
 * reads now succeed render, and the others show their error again.
 */
export function RetryButton({ size = "default", className }: { size?: "default" | "sm"; className?: string }) {
  const router = useRouter();
  const [retrying, startTransition] = useTransition();
  return (
    <Button
      type="button"
      size={size}
      className={className}
      disabled={retrying}
      onClick={() => startTransition(() => router.refresh())}
    >
      {retrying ? "Retrying…" : "Retry"}
    </Button>
  );
}
