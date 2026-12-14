import type { SandboxPlanEvent } from "@opencg/shared";

import { Badge } from "@/components/ui/badge";
import { inputsSummary, isSimulated, resultSummary, type AgentStepView } from "@/lib/agent";

export interface StepTimelineProps {
  plans: readonly SandboxPlanEvent[];
  steps: readonly AgentStepView[];
}

const NOT_VERIFIED = "The agent's own account; not verified";

/**
 * The plan revisions and the steps in order. The plan, the reasons and the
 * intents are the agent's words; the tool, arguments, result summary and
 * markers are what openCG saw. Everything is plain text.
 */
export function StepTimeline({ plans, steps }: StepTimelineProps) {
  return (
    <div className="space-y-5">
      <section aria-labelledby="plan-heading" className="space-y-2">
        <div className="flex flex-wrap items-baseline gap-2">
          <h3 id="plan-heading" className="text-sm font-semibold">
            Plan
          </h3>
          <span className="text-xs text-fg-muted">{NOT_VERIFIED}</span>
        </div>
        {plans.length ? (
          <ol className="space-y-2">
            {plans.map((plan) => (
              <li key={plan.revision} className="rounded-md border p-3 text-sm">
                <p className="font-medium">{plan.revision === 0 ? "Plan" : `Revision ${plan.revision}`}</p>
                {plan.reason ? <p className="text-xs text-fg-muted">{`Reason: ${plan.reason}`}</p> : null}
                <ol className="mt-1 list-decimal space-y-0.5 pl-5">
                  {plan.steps.map((line, i) => (
                    <li key={i} className="break-words">
                      {line}
                    </li>
                  ))}
                </ol>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-sm text-fg-muted">The agent has not stated a plan.</p>
        )}
      </section>

      <section aria-labelledby="steps-heading" className="space-y-2">
        <h3 id="steps-heading" className="text-sm font-semibold">
          Steps
        </h3>
        {steps.length ? (
          <ol className="space-y-2">
            {steps.map((item) => {
              const simulated = isSimulated(item.step);
              const args = item.call?.arguments;
              return (
              <li
                key={item.step.step}
                id={`step-${item.step.step}`}
                data-simulated={simulated || undefined}
                className={simulated ? "rounded-md border border-dashed bg-muted/40 p-3 text-sm" : "rounded-md border p-3 text-sm"}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{`Step ${item.step.step}`}</span>
                  <Badge variant="outline" className="font-mono">
                    {item.step.tool}
                  </Badge>
                  {simulated ? (
                    <Badge variant="secondary" className="border-dashed">
                      Simulated, not executed
                    </Badge>
                  ) : item.step.tool !== "submit_report" ? (
                    <Badge variant="outline">openCG lookup</Badge>
                  ) : null}
                  {item.step.dead_end ? <Badge variant="secondary">Dead end</Badge> : null}
                  {item.step.repeat ? <Badge variant="secondary">Repeat</Badge> : null}
                  {item.step.over_budget ? <Badge variant="destructive">Over budget</Badge> : null}
                </div>
                <p className="mt-1 break-words">
                  {item.step.intent ?? <span className="text-fg-muted">No intent stated</span>}
                </p>
                {item.step.intent ? <p className="text-xs text-fg-muted">{NOT_VERIFIED}</p> : null}
                <p className="mt-1 text-xs text-fg-muted">
                  {resultSummary(item)} <span>(Computed by openCG)</span>
                </p>
                {simulated ? (
                  <div className="mt-1 text-xs">
                    <p>
                      <span className="text-fg-muted">For agent: </span>
                      <span className="font-medium break-words">{item.step.agent ?? "unnamed"}</span>
                    </p>
                    {typeof args?.action === "string" ? (
                      <p className="break-words">
                        <span className="text-fg-muted">Action: </span>
                        {args.action}
                      </p>
                    ) : null}
                    {args?.inputs ? (
                      <p className="break-words">
                        <span className="text-fg-muted">Inputs: </span>
                        {inputsSummary(args.inputs as Record<string, unknown>)}
                      </p>
                    ) : null}
                  </div>
                ) : null}
                {item.call ? (
                  <details className="mt-1">
                    <summary className="cursor-pointer text-xs text-primary underline underline-offset-2">Arguments</summary>
                    <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-2 text-xs">
                      {item.call.arguments ? JSON.stringify(item.call.arguments, null, 2) : (item.call.raw_arguments ?? "none")}
                    </pre>
                  </details>
                ) : null}
              </li>
              );
            })}
          </ol>
        ) : (
          <p className="text-sm text-fg-muted">No steps yet.</p>
        )}
      </section>
    </div>
  );
}
