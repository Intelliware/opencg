import type { Metadata } from "next";

import { ConnectorCard } from "@/components/ConnectorCard";
import { IngestionRunRow } from "@/components/IngestionRunRow";
import { PageHeader } from "@/components/PageHeader";
import { Card } from "@/components/ui/card";
import { listConnectors, listRecentRuns, listRuns } from "@/lib/api";
import { PAGES } from "@/lib/pages";
import { RunNowPanel } from "./RunNowPanel";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.ingestion.title };

const STATUSES = ["queued", "running", "succeeded", "failed", "interrupted"];

type Search = { before?: string; source?: string; status?: string };

function first(value: string | string[] | undefined): string | undefined {
  return (Array.isArray(value) ? value[0] : value) || undefined;
}

// The link keeps the filter, so "Older runs" pages through the filtered list.
function historyHref(filter: Search, before?: string): string {
  const query = new URLSearchParams();
  if (filter.source) query.set("source", filter.source);
  if (filter.status) query.set("status", filter.status);
  if (before) query.set("before", before);
  const qs = query.toString();
  return qs ? `/ingestion?${qs}` : "/ingestion";
}

const selectClass =
  "h-8 rounded-md border bg-background px-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

export default async function IngestionPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const raw = await searchParams;
  const filter: Search = {
    before: first(raw.before),
    source: first(raw.source),
    status: first(raw.status),
  };
  // The connector cards summarise the latest runs, whatever the filter shows.
  const [connectors, recent, page] = await Promise.all([
    listConnectors(),
    listRecentRuns(),
    listRuns(filter),
  ]);
  const runs = page.runs;
  const sources = connectors.flatMap((c) => (c.sources ?? []).map((s) => s.name));
  const filtered = Boolean(filter.source || filter.status);

  const lastByConnector = new Map<string, string>();
  for (const r of recent) {
    if (!lastByConnector.has(r.connector)) {
      const when = new Date(r.started_at).toLocaleString();
      const summary = `${r.status}${
        r.status === "succeeded" && r.parents != null
          ? ` · ${r.parents} files / ${r.chunks} chunks`
          : ""
      } · ${when}`;
      lastByConnector.set(r.connector, summary);
    }
  }

  return (
    <>
      <PageHeader {...PAGES.ingestion} />

      <section className="mb-4">
        <h2 className="mb-2 text-base font-semibold">Connectors</h2>
        <div className="grid grid-cols-[repeat(auto-fit,minmax(240px,1fr))] gap-2">
          {connectors.length === 0 ? (
            <div className="text-muted-foreground">
              Could not reach ingestion service — is the stack up?
            </div>
          ) : (
            connectors.map((c) => (
              <ConnectorCard
                key={c.name}
                connector={c}
                lastRunSummary={lastByConnector.get(c.name)}
              />
            ))
          )}
        </div>
      </section>

      <section className="mb-4">
        <h2 className="mb-2 text-base font-semibold">Run now (git)</h2>
        <RunNowPanel />
      </section>

      <section>
        <h2 className="mb-2 text-base font-semibold">Run history</h2>
        <form method="get" action="/ingestion" className="mb-2 flex flex-wrap items-end gap-2">
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Source
            <select name="source" defaultValue={filter.source ?? ""} className={selectClass}>
              <option value="">All sources</option>
              {sources.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Status
            <select name="status" defaultValue={filter.status ?? ""} className={selectClass}>
              <option value="">Any status</option>
              {STATUSES.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="h-8 rounded-md border px-3 text-sm hover:bg-muted">
            Filter
          </button>
        </form>
        {runs.length === 0 ? (
          <div className="rounded-md border border-dashed p-6 text-muted-foreground">
            {filtered ? "No runs match this filter." : "No runs yet."}
          </div>
        ) : (
          // The rows have fixed tracks wider than a phone: they scroll here, not the
          // page. Nothing in them takes focus, so the card does, for the arrow keys.
          <Card
            tabIndex={0}
            role="region"
            aria-label="Ingestion run history"
            className="overflow-x-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <div className="min-w-[45rem]">
              <div className="grid grid-cols-[100px_1fr_100px_90px_90px_90px] gap-3 border-b bg-muted px-3 py-2 text-[11px] font-semibold uppercase text-muted-foreground">
                <span>status</span>
                <span>repo</span>
                <span>started</span>
                <span>duration</span>
                <span>files</span>
                <span>chunks</span>
              </div>
              {runs.map((r) => (
                <IngestionRunRow key={r.run_id} run={r} />
              ))}
            </div>
          </Card>
        )}
        {filter.before || page.next_before ? (
          <nav aria-label="Run history pages" className="mt-2 flex gap-4 text-sm">
            {filter.before ? <a href={historyHref(filter)}>Newest</a> : null}
            {page.next_before ? (
              <a href={historyHref(filter, page.next_before)}>Older runs</a>
            ) : null}
          </nav>
        ) : null}
      </section>
    </>
  );
}
