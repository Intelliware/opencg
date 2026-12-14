import type { SandboxReportEvent } from "@opencg/shared";

import { Badge } from "@/components/ui/badge";
import { OUTCOME_LABEL } from "@/lib/agent";

export interface AgentReportProps {
  report: SandboxReportEvent;
  /** Called with a citation label (`F2` or `N4`) and what it names. */
  onCite: (label: string, kind: "fragment" | "node") => void;
}

const OUTCOME_VARIANT = { done: "default", partial: "secondary", cannot_complete: "destructive" } as const;

/**
 * The report the agent submitted, as plain text with citation chips. A chip is
 * a button only when the report's own citation list resolves it; the rest are
 * marked unknown. What openCG set (the reason, the budget) is worded as ours.
 */
export function AgentReport({ report, onCite }: AgentReportProps) {
  const kinds = new Map(report.citations.map((c) => [c.label, c.kind]));
  return (
    <section aria-labelledby="agent-report-heading" className="space-y-3 rounded-md border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="agent-report-heading" className="text-base font-semibold">
          Report
        </h2>
        <Badge variant={OUTCOME_VARIANT[report.outcome]} data-testid="report-outcome">
          {OUTCOME_LABEL[report.outcome]}
        </Badge>
        <span className="text-xs text-fg-muted">{"The agent's own account; not verified"}</span>
      </div>
      {report.reason ? <p className="text-warning-fg">{`openCG: ${report.reason}.`}</p> : null}
      {report.budget_reached ? <p className="text-warning-fg">The tool-call budget was reached before the agent finished.</p> : null}
      {report.findings.length ? (
        <div className="space-y-1">
          <h3 className="font-medium">Findings</h3>
          <ul className="space-y-2">
            {report.findings.map((finding, i) => (
              <li key={i} className="whitespace-pre-wrap break-words">
                {finding.text}
                {finding.citations.map((label) => {
                  const kind = kinds.get(label);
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
                })}
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="text-fg-muted">No findings were reported.</p>
      )}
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
