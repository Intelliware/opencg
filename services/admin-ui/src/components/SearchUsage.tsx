import type { ProviderUsage } from "@opencg/shared";
import { summarizeCost } from "@/lib/cost";
import { cn } from "@/lib/utils";
import { CostBreakdown } from "./CostBreakdown";
import { CostValue } from "./CostValue";

export interface SearchUsageProps {
  model: string;
  provider: string;
  tokensIn: number;
  /** Estimated USD cost; null when unpriced, absent from pipelines that predate cost recording. */
  costUsd?: number | null;
  className?: string;
}

/** What one vector search spent, in plain labels, with the cost by provider beneath. */
export function SearchUsage({ model, provider, tokensIn, costUsd, className }: SearchUsageProps) {
  const providers: ProviderUsage[] | null =
    costUsd === undefined
      ? null
      : [{ provider, model, tokens_in: tokensIn, tokens_out: 0, cost_usd: costUsd }];
  const items = [
    { label: "Embedding model", value: <code className="break-all">{model}</code> },
    { label: "Provider", value: <code>{provider}</code> },
    { label: "Query tokens", value: <span className="tabular-nums">{tokensIn}</span> },
    {
      label: "Estimated cost",
      value: <CostValue summary={summarizeCost(costUsd, providers)} compact />,
    },
  ];
  return (
    <section aria-label="Search usage" data-testid="search-usage" className={cn("space-y-2", className)}>
      <dl className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {items.map((item) => (
          <div key={item.label} className="flex min-w-0 items-center gap-1">
            <dt className="text-muted-foreground">{item.label}</dt>
            <dd className="min-w-0">{item.value}</dd>
          </div>
        ))}
      </dl>
      <details className="text-xs text-muted-foreground">
        <summary className="inline-flex min-h-[24px] cursor-pointer items-center text-primary underline-offset-4 hover:underline">
          What&rsquo;s this?
        </summary>
        <p className="mt-1">Each search turns your query into a vector once. This is what that cost.</p>
      </details>
      {providers ? <CostBreakdown total={costUsd} providers={providers} /> : null}
    </section>
  );
}
