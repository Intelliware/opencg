import { AlertCircle, CheckCircle2, Circle } from "lucide-react";
import Link from "next/link";

import type { GettingStartedStep, StepState } from "@/lib/overview-stats";
import { cn } from "@/lib/utils";

const STATE: Record<StepState, { icon: typeof Circle; className: string; label: string }> = {
  done: { icon: CheckCircle2, className: "text-success-fg", label: "Done" },
  todo: { icon: Circle, className: "text-fg-muted", label: "Not done" },
  unknown: { icon: AlertCircle, className: "text-warning-fg", label: "Couldn't check" },
};

export interface GettingStartedProps {
  steps: GettingStartedStep[];
}

/**
 * Two next steps for a newcomer, ticked from real data (design D7). The page
 * renders nothing instead of this once every step is done.
 */
export function GettingStarted({ steps }: GettingStartedProps) {
  return (
    <section aria-labelledby="getting-started-title" className="rounded-xl border bg-card p-4 text-card-foreground shadow">
      <h2 id="getting-started-title" className="text-sm font-semibold">
        Get started
      </h2>
      <ol className="mt-2 space-y-1">
        {steps.map((step) => {
          const { icon: Icon, className, label } = STATE[step.state];
          return (
            <li key={step.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
              <Icon className={cn("h-4 w-4 shrink-0", className)} aria-hidden />
              <span className={cn(step.state === "done" && "text-fg-muted line-through")}>{step.title}</span>
              <span className={cn("text-xs", className)}>{label}</span>
              {step.state !== "done" ? (
                <Link href={step.href} className="ml-auto text-xs font-medium text-foreground underline underline-offset-2">
                  {step.linkLabel}
                  <span aria-hidden> ›</span>
                </Link>
              ) : null}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
