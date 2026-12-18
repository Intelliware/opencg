import { AlertTriangle, type LucideIcon } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { TITLE_CLASS } from "@/components/PageHeader";
import { RetryButton } from "@/components/RetryButton";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface ErrorStateProps {
  title: string;
  description?: ReactNode;
  /**
   * The ID to quote when reporting it: the server's error digest, or one the
   * error boundary generated. `null` holds its place until it exists;
   * leave it out where there is nothing to quote, as on the not-found page.
   */
  reference?: string | null;
  icon?: LucideIcon;
  /** `neutral` where nothing failed, such as an address that does not exist. */
  tone?: "danger" | "neutral";
  /** The way out: Retry, and links that stay inside the admin UI. */
  children?: ReactNode;
  /**
   * `page` replaces the page, so its title is the `h1`. `card` fills one
   * overview card after its own read failed: an `h3` under the card's `h2`,
   * Retry and a link to service status built in, and no reference ID (the
   * failure was caught and named, so no log line would match one).
   */
  variant?: "page" | "card";
  className?: string;
}

/** What a route shows when it cannot render, inside the shell (design D7). */
export function ErrorState({
  title,
  description,
  reference,
  icon: Icon = AlertTriangle,
  tone = "danger",
  children,
  variant = "page",
  className,
}: ErrorStateProps) {
  if (variant === "card") {
    return (
      <div className={cn("flex h-full min-w-0 flex-col justify-center gap-2", className)}>
        <div className="flex items-start gap-2">
          <Icon className="mt-0.5 h-4 w-4 shrink-0 text-danger-fg" aria-hidden />
          <div className="min-w-0 space-y-0.5">
            <h3 className="text-sm font-medium">{title}</h3>
            {description ? <div className="text-xs text-fg-muted">{description}</div> : null}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <RetryButton size="sm" className="relative z-10" />
          <Button variant="outline" size="sm" asChild className="relative z-10">
            <Link href="/help">Check service status</Link>
          </Button>
        </div>
      </div>
    );
  }
  return (
    <div className={cn("flex max-w-xl flex-col items-start gap-4 py-8", className)}>
      <span
        className={cn(
          "flex h-10 w-10 items-center justify-center rounded-full",
          tone === "danger" ? "bg-danger-subtle text-danger-fg" : "bg-muted text-fg-muted",
        )}
      >
        <Icon className="h-5 w-5" aria-hidden />
      </span>
      <div className="space-y-1">
        <h1 className={TITLE_CLASS}>{title}</h1>
        {description ? <div className="text-sm text-fg-muted">{description}</div> : null}
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
      {reference === undefined ? null : (
        <p className="text-xs text-fg-muted">
          Reference{" "}
          {reference === null ? (
            // A fixed-width placeholder until the effect generates the ID.
            <span className="inline-block h-4 w-[10ch] translate-y-0.5 rounded bg-muted align-baseline" aria-hidden />
          ) : (
            <code className="rounded bg-muted px-1 py-0.5 font-mono text-foreground">{reference}</code>
          )}
        </p>
      )}
    </div>
  );
}
