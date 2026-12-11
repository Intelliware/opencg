import type { ConnectorStatus, SourceStatus } from "@opencg/shared";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export interface ConnectorCardProps {
  connector: ConnectorStatus;
  lastRunSummary?: string;
}

export function ConnectorCard({ connector, lastRunSummary }: ConnectorCardProps) {
  const sources = connector.sources ?? [];
  return (
    <Card className={cn(!connector.supported && "bg-muted/50 opacity-70")}>
      <CardHeader className="flex-row items-baseline gap-2 space-y-0 p-4 pb-0">
        <CardTitle className="text-sm">{connector.name}</CardTitle>
        <Badge
          variant={connector.supported ? "secondary" : "outline"}
          className={cn(
            "px-1.5 py-0 text-[11px]",
            connector.supported
              ? "text-emerald-600 dark:text-emerald-400"
              : "text-amber-600 dark:text-amber-400",
          )}
        >
          {connector.supported ? "supported" : "deferred"}
        </Badge>
      </CardHeader>
      <CardContent className="p-4 pt-0">
        {connector.reason ? (
          <p className="mt-1.5 text-xs text-muted-foreground">{connector.reason}</p>
        ) : null}
        {lastRunSummary ? (
          <p className="mt-1.5 text-xs">
            <span className="text-muted-foreground">last run:</span> {lastRunSummary}
          </p>
        ) : null}
        {sources.length > 0 ? (
          <ul className="mt-2 space-y-1.5 border-t pt-2" aria-label={`${connector.name} sources`}>
            {sources.map((source) => (
              <SourceRow key={source.name} source={source} />
            ))}
          </ul>
        ) : null}
      </CardContent>
    </Card>
  );
}

const STATUS_STYLE: Record<
  SourceStatus["status"],
  { variant: "secondary" | "destructive" | "outline"; className: string }
> = {
  scheduled: { variant: "secondary", className: "text-emerald-600 dark:text-emerald-400" },
  running: { variant: "secondary", className: "text-amber-600 dark:text-amber-400" },
  retrying: { variant: "outline", className: "text-amber-600 dark:text-amber-400" },
  failed: { variant: "destructive", className: "" },
  manual: { variant: "outline", className: "text-muted-foreground" },
};

function when(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "—";
}

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

function SourceRow({ source }: { source: SourceStatus }) {
  const style = STATUS_STYLE[source.status];
  const errors = source.error_count ?? 0;
  const embedErrors = source.embed_errors ?? 0;
  return (
    <li className="text-xs">
      <div className="flex items-baseline gap-2">
        <span className="font-mono">{source.name}</span>
        <Badge variant={style.variant} className={cn("px-1.5 py-0 text-[11px]", style.className)}>
          {source.status}
        </Badge>
        {errors > 0 ? (
          <span
            className="text-red-600 dark:text-red-400"
            title={source.last_error ?? undefined}
          >
            {plural(errors, "error")}
          </span>
        ) : null}
      </div>
      <div className="text-muted-foreground">
        last run: {when(source.last_run_at)}
        {source.last_status ? ` · ${source.last_status}` : ""}
        {" · "}next: {when(source.next_run_at)}
        {embedErrors > 0 ? ` · ${plural(embedErrors, "embedding error")}` : ""}
      </div>
    </li>
  );
}
