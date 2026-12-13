"use client";

import { useId } from "react";
import { ExternalLink } from "lucide-react";

import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface InstallButtonProps {
  /** A client's own install link (`vscode:`, `cursor://`) or its web page. */
  href: string;
  label: string;
  /** Why the button can't be used; it then stays focusable and says so. */
  disabledReason?: string | null;
  variant?: "default" | "outline";
}

/** Opens an AI tool with openCG filled in; the tool asks the user to confirm. */
export function InstallButton({ href, label, disabledReason, variant = "default" }: InstallButtonProps) {
  const reasonId = useId();
  const web = href.startsWith("https://");
  if (disabledReason) {
    return (
      <div className="space-y-1">
        <button
          type="button"
          aria-disabled="true"
          aria-describedby={reasonId}
          onClick={(event) => event.preventDefault()}
          className={cn(buttonVariants({ variant }), "cursor-not-allowed opacity-50")}
        >
          {label}
        </button>
        <p id={reasonId} className="text-xs text-fg-muted">
          {disabledReason}
        </p>
      </div>
    );
  }
  return (
    <a
      href={href}
      {...(web ? { target: "_blank", rel: "noreferrer" } : {})}
      className={cn(buttonVariants({ variant }), "no-underline")}
    >
      {label}
      {web ? (
        <>
          <ExternalLink className="h-3.5 w-3.5" aria-hidden />
          <span className="sr-only"> (opens in a new tab)</span>
        </>
      ) : null}
    </a>
  );
}
