import { ShieldAlert } from "lucide-react";

import { POLICY_UNAVAILABLE_MESSAGE } from "@/lib/policy";
import { cn } from "@/lib/utils";

/** Shown instead of graph data when the pipeline can't reach its access policy. */
export function PolicyUnavailable({ className }: { className?: string }) {
  return (
    <div
      role="alert"
      className={cn(
        "flex items-start gap-2 rounded-md border border-amber-500/50 bg-amber-500/5 px-3 py-2 text-sm text-amber-800 dark:text-amber-200",
        className,
      )}
    >
      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <p>
        <strong>Access policy unavailable.</strong> {POLICY_UNAVAILABLE_MESSAGE}
      </p>
    </div>
  );
}
