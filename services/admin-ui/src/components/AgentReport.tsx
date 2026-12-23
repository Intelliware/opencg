import type { SandboxReportEvent } from "@opencg/shared";

import { Badge } from "@/components/ui/badge";
import { OUTCOME_LABEL, inputsSummary } from "@/lib/agent";

export interface AgentReportProps {
  report: SandboxReportEvent;
  /** Called with a context label (`F2` or `N4`) and what it names. */
  onCite: (label: string, kind: "fragment" | "node") => void;
  /** Labels the run actually produced; a chip for any other label is marked unknown. */
  known?: ReadonlySet<string>;
  /** The label of the model that planned the run. */
  modelLabel?: string | null;
}

const OUTCOME_VARIANT = { done: "default", partial: "secondary", cannot_complete: "destructive" } as const;

/**
 * The orchestration plan the agent submitted: work items for downstream agents,
 * with findings, gaps and next actions. All plain text. A chip is a button
 * only when the run produced that label; the rest are marked unknown. What
 * openCG set (the reason, the budget) is worded as ours.
 */
export function AgentReport({ report, onCite, known, modelLabel }: AgentReportProps) {
  const kinds = new Map(report.citations.map((c) => [c.label, c.kind]));
  const resolve = (label: string): "fragment" | "node" | null => {
    if (kinds.has(label)) return kinds.get(label) ?? null;
    if (known?.has(label)) return label.startsWith("N") ? "node" : "fragment";
    return null;
  };
  const chip = (label: string) => {
    const kind = resolve(label);
    return kind ? (
      <button
        key={label}
        type="button"
        onClick={() => onCite(label, kind)}
        aria-label={kind === "fragment" ? `Show source ${label}` : `Show node ${label}`}
        className="mx-0.5 rounded border bg-muted px-1.5 font-mono text-xs text-primary hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        {label}
      </button>
    ) : (
      <span key={label} className="mx-0.5 rounded border border-dashed px-1.5 font-mono text-xs text-warning-fg" title="Nothing in this run has this label">
        {label}?
      </span>
    );
  };
  const items = report.work_items ?? [];
  return (
    <section aria-labelledby="agent-report-heading" className="space-y-3 rounded-md border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="agent-report-heading" className="text-base font-semibold">
          Orchestration plan
        </h2>
        <Badge variant={OUTCOME_VARIANT[report.outcome]} data-testid="report-outcome">
          {OUTCOME_LABEL[report.outcome]}
        </Badge>
        <span className="text-xs text-fg-muted">{"The agent's own account; not verified"}</span>
        {modelLabel ? (
          <span className="text-xs text-fg-muted" data-testid="report-model">
            {`Model: ${modelLabel}`}
          </span>
        ) : null}
      </div>
      <p className="text-xs text-fg-muted">Simulated: nothing below has been executed.</p>
      {report.reason ? <p className="text-warning-fg">{`openCG: ${report.reason}.`}</p> : null}
      {report.budget_reached ? <p className="text-warning-fg">The tool-call budget was reached before the agent finished.</p> : null}

      <div className="space-y-1">
        <h3 className="font-medium">Work items</h3>
        {items.length ? (
          <ol aria-label="Work items" className="space-y-2">
            {items.map((item) => (
              <li key={item.id} id={`work-item-${item.id}`} className="space-y-1 rounded-md border border-dashed p-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="outline" className="font-mono">
                    {item.id}
                  </Badge>
                  <span className="font-medium break-words">{item.agent}</span>
                  <span className="break-words font-mono text-xs">{item.action}</span>
                </div>
                <p className="break-words text-xs text-fg-muted">{`Inputs: ${inputsSummary(item.inputs)}`}</p>
                <p className="text-xs">
                  <span className="text-fg-muted">Context:</span>
                  {item.context.length ? item.context.map(chip) : <span className="ml-1 text-fg-muted">none cited</span>}
                </p>
                <p className="text-xs text-fg-muted">{item.depends_on.length ? `Depends on ${item.depends_on.join(", ")}` : "No dependencies"}</p>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-fg-muted">No work items were planned.</p>
        )}
      </div>

      {report.findings.length ? (
        <div className="space-y-1">
          <h3 className="font-medium">Findings</h3>
          <ul className="space-y-2">
            {report.findings.map((finding, i) => (
              <li key={i} className="whitespace-pre-wrap break-words">
                {finding.text}
                {finding.citations.map(chip)}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {report.unknown_citations.length ? (
        <p className="text-xs text-warning-fg">Cited labels with no source or node: {report.unknown_citations.join(", ")}</p>
      ) : null}
      {report.gaps.length ? (
        <div className="space-y-1">
          <h3 className="font-medium">Gaps</h3>
          <ul className="list-disc space-y-1 pl-5">
            {report.gaps.map((gap, i) => (
              <li key={i} className="break-words">
                {gap}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {report.next_actions.length ? (
        <div className="space-y-1">
          <h3 className="font-medium">Next actions</h3>
          <ul className="list-disc space-y-1 pl-5">
            {report.next_actions.map((action, i) => (
              <li key={i} className="break-words">
                {action}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
