"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, useTransition } from "react";

import { ErrorState } from "@/components/ErrorState";
import { Button } from "@/components/ui/button";

/** A short ID to quote: enough to find the console line, short enough to read out. */
const generateReference = (): string => crypto.randomUUID().slice(0, 8);

/**
 * The one error boundary. No route has its own layout, so it already renders
 * inside the shell, and per-segment copies would add nothing (design D7).
 */
export default function RouteError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const router = useRouter();
  const [retrying, startTransition] = useTransition();
  // Generated after render, never during it: the server and client renders of
  // the boundary must match, and an ID per incident must not be a tree position.
  const [generated, setGenerated] = useState<string | null>(null);

  useEffect(() => {
    if (error.digest) {
      console.error(`[opencg/admin-ui] error ${error.digest}`, error);
      return;
    }
    const reference = generateReference();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the reference must not be generated during render (see above)
    setGenerated(reference);
    console.error(`[opencg/admin-ui] error ${reference}`, error);
  }, [error]);

  // A bare reset() re-renders the boundary from the failed server payload, so a
  // Server Component error would never recover: refresh fetches the route again.
  const retry = () =>
    startTransition(() => {
      router.refresh();
      reset();
    });

  return (
    <ErrorState
      title="Couldn't load this page"
      description="Something went wrong while loading it. Try again, or check whether the services are answering."
      reference={error.digest ?? generated}
    >
      <Button type="button" onClick={retry} disabled={retrying}>
        {retrying ? "Retrying…" : "Retry"}
      </Button>
      <Button variant="outline" asChild>
        <Link href="/help">Check service status</Link>
      </Button>
    </ErrorState>
  );
}
