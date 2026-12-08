import type { ProviderUsage } from "@opencg/shared";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { CostBreakdown } from "./CostBreakdown";
import { TokenBar } from "./TokenBar";

export interface AuditRecordViewProps {
  record: {
    id: number;
    created_at: string;
    correlation_id: string;
    tenant: string;
    principal: string;
    roles: string[];
    tool: string;
    query: string;
    candidate_ids: string[];
    final_entity_ids: string[];
    final_context_hash: string;
    tokens_in: number;
    tokens_out: number;
    latency_ms: number;
    outcome: "ok" | "error";
    error_code?: string | null;
    /** Null/absent on rows written before cost was recorded. */
    estimated_cost_usd?: number | null;
    usage_by_provider?: readonly ProviderUsage[] | null;
  };
}

function Pair({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <div className="text-xs text-muted-foreground">{label}</div>
      <div
        className={cn(
          "break-all",
          typeof value === "string" && value.length > 20 && "font-mono"
        )}
      >
        {value}
      </div>
    </div>
  );
}

/** The record's outcome, shown in the page header's actions. */
export function AuditOutcomeBadge({ outcome }: { outcome: AuditRecordViewProps["record"]["outcome"] }) {
  return (
    <Badge variant={outcome === "ok" ? "secondary" : "destructive"} className={cn(outcome === "ok" && "text-success-fg")}>
      {outcome.toUpperCase()}
    </Badge>
  );
}

const SECTION_HEADING = "mb-1 text-xs font-normal text-muted-foreground";

/**
 * The record's fields and sections. Its title, `Audit #<id>`, is the page
 * header's `h1`, so the sections below are `h2`s (design D7).
 */
export function AuditRecordView({ record }: AuditRecordViewProps) {
  return (
    <article className="flex flex-col gap-4">
      <Card>
        <CardContent className="grid min-w-0 grid-cols-1 gap-3 p-3 sm:grid-cols-3">
          <Pair label="created_at" value={new Date(record.created_at).toLocaleString()} />
          <Pair label="correlation_id" value={record.correlation_id} />
          <Pair label="tenant" value={record.tenant} />
          <Pair label="principal" value={record.principal} />
          <Pair label="roles" value={record.roles.join(", ")} />
          <Pair label="tool" value={record.tool} />
          <Pair label="latency_ms" value={`${record.latency_ms} ms`} />
          <Pair label="final_context_hash" value={record.final_context_hash.slice(0, 16) + "…"} />
          <Pair label="error_code" value={record.error_code ?? "—"} />
        </CardContent>
      </Card>

      <section>
        <h2 className={SECTION_HEADING}>Query</h2>
        <pre className="m-0 whitespace-pre-wrap break-words rounded-md bg-muted p-3 text-sm">{record.query}</pre>
      </section>

      <section>
        <h2 className={SECTION_HEADING}>Token usage</h2>
        <TokenBar tokens_in={record.tokens_in} tokens_out={record.tokens_out} />
      </section>

      <section>
        <h2 className={SECTION_HEADING}>Estimated cost by provider</h2>
        <CostBreakdown
          total={record.estimated_cost_usd}
          providers={record.usage_by_provider}
        />
      </section>

      <section>
        <h2 className={SECTION_HEADING}>
          Candidates ({record.candidate_ids.length}) → final ({record.final_entity_ids.length})
        </h2>
        <ul className="m-0 list-disc pl-5">
          {record.final_entity_ids.map((id) => (
            <li key={id} className="break-all font-mono">
              {id}
            </li>
          ))}
        </ul>
      </section>
    </article>
  );
}
