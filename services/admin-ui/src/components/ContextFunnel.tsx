import type { RetrievalFunnel } from "@opencg/shared";

export interface ContextFunnelProps {
  funnel: RetrievalFunnel;
}

interface Stage {
  key: string;
  label: string;
  count: number;
}

/** The funnel's stages in the order retrieval runs them; entitlement only when the trace has it (design D18). */
function stagesOf(f: RetrievalFunnel): Stage[] {
  const stages: Stage[] = [
    { key: "dense", label: "Found by meaning", count: f.dense },
    { key: "lexical", label: "Found by keywords", count: f.lexical },
    { key: "fused", label: "Combined", count: f.fused },
  ];
  if (f.entitlement_removed !== null) {
    stages.push({ key: "entitlement", label: "Removed: caller can’t read", count: f.entitlement_removed });
  }
  stages.push(
    { key: "superseded", label: "Removed: superseded", count: f.superseded_removed },
    { key: "top-k", label: "Beyond top-k", count: f.beyond_top_k },
    { key: "rerank", label: "Cut by rerank", count: f.rerank_cut },
    { key: "duplicate", label: "Near-duplicates", count: f.duplicate_removed },
    { key: "budget", label: "Cut for budget", count: f.budget_cut },
    { key: "returned", label: "Returned", count: f.returned },
  );
  return stages;
}

/** How a retrieval narrowed its candidates to the context the model got. Titles are plain text. */
export function ContextFunnel({ funnel }: ContextFunnelProps) {
  return (
    <section aria-labelledby="context-funnel-heading" className="space-y-2 rounded-md border p-3">
      <div className="flex flex-wrap items-baseline gap-2">
        <h3 id="context-funnel-heading" className="text-sm font-semibold">
          How this context was built
        </h3>
        <span className="text-xs text-fg-muted">Computed by openCG</span>
      </div>
      <ol className="flex flex-wrap gap-2">
        {stagesOf(funnel).map((stage) => (
          <li key={stage.key} data-stage={stage.key} className="min-w-[5.5rem] rounded border bg-muted px-2 py-1 text-xs">
            <span className="block text-fg-muted">{stage.label}</span>
            <span className="text-sm font-semibold">{stage.count}</span>
          </li>
        ))}
      </ol>
      {funnel.budget_cut_titles.length ? (
        <div className="text-xs">
          <p className="font-medium">Left out to stay within the token budget:</p>
          <ul className="list-disc pl-5 text-fg-muted">
            {funnel.budget_cut_titles.map((title, i) => (
              <li key={`${i}-${title}`} className="break-words">
                {title}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
