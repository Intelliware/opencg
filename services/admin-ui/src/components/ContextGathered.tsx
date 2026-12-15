import type { GraphContextNode, RetrievalExplanation } from "@opencg/shared";

import { SourceFragmentCard } from "@/components/SourceFragmentCard";
import { Badge } from "@/components/ui/badge";
import { type ContextUse, type GatheredGroup } from "@/lib/agent";
import { fragmentExplanations, nodeReason } from "@/lib/sandbox";
import { cn } from "@/lib/utils";

export interface ContextGatheredProps {
  groups: readonly GatheredGroup[];
  /** What relies on each label, from the plan's work items and findings. */
  use: ReadonlyMap<string, ContextUse>;
  explanations: ReadonlyMap<string, RetrievalExplanation>;
  allNodes: readonly GraphContextNode[];
  /** The label a report chip chose. */
  highlighted?: string | null;
  /** False until the agent has submitted a plan; before then nothing is "unused" yet. */
  planned?: boolean;
}

const USAGE = { used: "Used in the plan", unused: "Not used in the plan" };

function ReliedOnBy({ label, use, planned }: { label: string; use: ReadonlyMap<string, ContextUse>; planned: boolean }) {
  const u = use.get(label);
  const parts = [
    u?.workItems.length ? `Work items ${u.workItems.join(", ")}` : null,
    u?.findings.length ? `${u.findings.length === 1 ? "Finding" : "Findings"} ${u.findings.join(", ")}` : null,
  ].filter(Boolean);
  if (!planned) return null;
  return parts.length ? (
    <p className="text-xs">
      <span className="text-fg-muted">Relied on by: </span>
      {parts.join("; ")}
    </p>
  ) : (
    <p className="text-xs text-warning-fg">Not used in the plan</p>
  );
}

/**
 * Everything the run retrieved from openCG, grouped by the step that retrieved
 * it, with why each fragment was chosen and what in the plan relies on it.
 */
export function ContextGathered({ groups, use, explanations, allNodes, highlighted = null, planned = true }: ContextGatheredProps) {
  const reasons = fragmentExplanations(explanations.values());
  if (!groups.length) return <p className="text-sm text-fg-muted">The agent has not retrieved anything yet.</p>;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-baseline gap-2">
        <h3 className="text-sm font-semibold">Context gathered</h3>
        <span className="text-xs text-fg-muted">Computed by openCG</span>
      </div>
      <p className="text-xs text-fg-muted">
        Each group is one step. The intent beside it is the agent’s own account; not verified. The rest is what openCG returned.
      </p>
      {groups.map(({ step, fragments, nodes }) => (
        <section key={step.step.step} aria-label={`Context from step ${step.step.step}`} className="space-y-2">
          <div className="space-y-0.5">
            <h4 className="flex flex-wrap items-center gap-2 text-sm font-semibold">
              {`Step ${step.step.step}`}
              <Badge variant="outline" className="font-mono">
                {step.step.tool}
              </Badge>
            </h4>
            <p className="break-words text-xs text-fg-muted">{step.step.intent ?? "No intent stated"}</p>
          </div>
          {fragments.length ? (
            <ul className="space-y-2">
              {fragments.map((f) => (
                <SourceFragmentCard
                  key={f.label}
                  fragment={f}
                  cited={!planned || (use.get(f.label)?.workItems.length ?? 0) + (use.get(f.label)?.findings.length ?? 0) > 0}
                  usageLabels={planned ? USAGE : { used: "Retrieved", unused: "Retrieved" }}
                  highlighted={highlighted === f.label}
                  auditId={step.result?.audit_id}
                  reason={reasons.get(f.label)}
                  footer={<ReliedOnBy label={f.label} use={use} planned={planned} />}
                />
              ))}
            </ul>
          ) : null}
          {nodes.length ? (
            <ul className="space-y-2">
              {nodes.map((n) => {
                const u = use.get(n.label ?? "");
                const unused = planned && !u;
                return (
                  <li
                    key={n.concept_id}
                    id={`gathered-node-${n.label}`}
                    data-highlighted={highlighted === n.label || undefined}
                    className={cn("space-y-1 rounded-md border p-3 text-sm", highlighted === n.label && "border-primary ring-2 ring-primary/40")}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant="outline" className="font-mono">
                        {n.label}
                      </Badge>
                      <span className="min-w-0 flex-1 break-words font-medium">{n.name}</span>
                      <Badge variant={unused ? "secondary" : "default"}>{planned ? (unused ? USAGE.unused : USAGE.used) : "Retrieved"}</Badge>
                    </div>
                    <p className="text-xs text-fg-muted">{nodeReason(n, allNodes)}</p>
                    <ReliedOnBy label={n.label ?? ""} use={use} planned={planned} />
                  </li>
                );
              })}
            </ul>
          ) : null}
        </section>
      ))}
    </div>
  );
}
