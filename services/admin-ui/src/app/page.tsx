import { BarChart } from "@tremor/react";
import type { Metadata } from "next";
import { Suspense } from "react";

import { BreakdownCard } from "@/components/BreakdownCard";
import { PageHeader } from "@/components/PageHeader";
import { RankedList } from "@/components/RankedList";
import { StatCard } from "@/components/StatCard";
import { Skeleton } from "@/components/ui/skeleton";
import {
  listConnectors,
  listEntities,
  listEntitySources,
  listGraphEdges,
  listRecentAudits,
  topSources,
} from "@/lib/api";
import { PAGES } from "@/lib/pages";
import { PolicyUnavailableError } from "@/lib/policy";

export const dynamic = "force-dynamic";

// The root layout's title template applies to child segments, not to the page
// in its own segment, so the overview spells its title out.
export const metadata: Metadata = { title: { absolute: `${PAGES.overview.title} · openCG` } };

function queriesPerDay(audits: readonly { created_at: string }[]) {
  const byDay = new Map<string, number>();
  for (const a of audits) {
    const day = a.created_at.slice(0, 10);
    byDay.set(day, (byDay.get(day) ?? 0) + 1);
  }
  return [...byDay.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .slice(-14)
    .map(([day, queries]) => ({ day: day.slice(5), queries }));
}

// The overview has no loading.tsx: a root one would wrap every route, and it
// made row clicks hang on Next 15.5 (design D7). Its body streams in instead.
export default function HomePage() {
  return (
    <>
      <PageHeader {...PAGES.overview} />
      <Suspense fallback={<OverviewSkeleton />}>
        <OverviewBody />
      </Suspense>
    </>
  );
}

async function OverviewBody() {
  const [audits, entities, sources, candidateEdges, connectors] = await Promise.all([
    listRecentAudits(100),
    // Only the visible total is needed here; the source counts come from the server.
    listEntities({ limit: 1 }),
    listEntitySources(),
    listGraphEdges({ state: "candidate", limit: 1 }).catch((error: unknown) => {
      if (error instanceof PolicyUnavailableError) return null;
      throw error;
    }),
    listConnectors(),
  ]);

  const supportedConnectors = connectors.filter((c) => c.supported).length;
  const chartData = queriesPerDay(audits);

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Recent queries" value={audits.length} />
        <StatCard label="Entities" value={entities.total} />
        <StatCard
          label="Candidate edges"
          value={candidateEdges?.total ?? 0}
          error={candidateEdges ? undefined : "Access policy unavailable"}
        />
        <StatCard
          label="Connectors"
          value={supportedConnectors}
          error={connectors.length === 0 ? "ingestion unreachable" : undefined}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <BreakdownCard title="Query activity" description="Audited retrievals per day (recent)">
          {chartData.length === 0 ? (
            <p className="text-sm text-muted-foreground">No queries audited yet.</p>
          ) : (
            <BarChart
              data={chartData}
              index="day"
              categories={["queries"]}
              colors={["chart-1"]}
              className="h-56"
              showLegend={false}
            />
          )}
        </BreakdownCard>
        <RankedList
          title="Top sources by entities"
          items={topSources(sources)}
          emptyMessage={
            sources === null
              ? "Source counts unavailable"
              : "Nothing ingested yet — try make ingest-git REPO=…"
          }
        />
      </div>
    </div>
  );
}

/** The current stat row and two cards, until redesign-admin-overview rebuilds them (design D8). */
function OverviewSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true">
      <span className="sr-only">Loading…</span>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="h-[7.5rem] rounded-xl" />
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-80 rounded-xl" />
        <Skeleton className="h-80 rounded-xl" />
      </div>
    </div>
  );
}
