import { Inbox, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface EmptyStateProps {
  title: string;
  /** One sentence: why it is empty, or what fills it. */
  description?: ReactNode;
  icon?: LucideIcon;
  /** The primary action, and at most one more. */
  children?: ReactNode;
  className?: string;
}

/**
 * A list or panel with nothing in it yet, and the way to fill it. Its title is
 * an `h2`: it sits under the page's `h1`.
 */
export function EmptyState({ title, description, icon: Icon = Inbox, children, className }: EmptyStateProps) {
  return (
    <div className={cn("flex flex-col items-center gap-3 rounded-lg border border-dashed px-6 py-10 text-center", className)}>
      <span className="flex h-10 w-10 items-center justify-center rounded-full bg-muted text-fg-muted">
        <Icon className="h-5 w-5" aria-hidden />
      </span>
      <div className="max-w-md space-y-1">
        <h2 className="text-base font-semibold">{title}</h2>
        {description ? <p className="text-sm text-fg-muted">{description}</p> : null}
      </div>
      {children ? <div className="flex flex-wrap items-center justify-center gap-2">{children}</div> : null}
    </div>
  );
}
