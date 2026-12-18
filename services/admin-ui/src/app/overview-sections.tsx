// The overview's server components (design D1, D3, D5). The page streams in two
// levels: <OverviewBody> awaits the entity total and the audit read, then places
// the checklist and the grid; the four cards that read other endpoints are
// their own Suspense boundaries inside it. Every number and time is formatted
// here, on the server, from one `now`.

import { BarChart } from "@tremor/react";
import type { IngestionRun } from "@opencg/shared";
import Link from "next/link";
import { Suspense, type ReactNode } from "react";

import { ActivityList, type ActivityItem, type ActivityTone } from "@/components/ActivityList";
import { BreakdownCard } from "@/components/BreakdownCard";
import { GettingStarted } from "@/components/GettingStarted";
import { OverviewCard } from "@/components/OverviewCard";
import { RankedList } from "@/components/RankedList";
import { StatCard } from "@/components/StatCard";
import type { AuditRow } from "@/lib/api";
import {
  OVERVIEW_AUDIT_LIMIT,
  readAudits,
  readCandidateTotal,
  readConnectors,
  readEntitySources,
  readEntityTotal,
  readRecentRuns,
  requestTime,
  type Read,
} from "@/lib/overview";
import {
  bucketQueriesByDay,
  countQueries,
  describeActivity,
  describeFailure,
  formatAbsoluteUtc,
  formatCount,
  formatLongDay,
  formatMoreSources,
  formatQueryCount,
  formatRelativeTime,
  gettingStartedSteps,
  rankSources,
} from "@/lib/overview-stats";

const ROWS = 5;

/** The failed read's message, or undefined when it worked. */
function failure<T>(read: Read<T>): string | undefined {
  return read.ok ? undefined : describeFailure(read.service, read.reason);
}

/** A card's loading frame: its title and its final height, so streaming moves nothing. */
function CardFallback({ title, size }: { title: string; size: "stat" | "panel" }) {
  return <OverviewCard title={title} size={size} state="loading" />;
}

function InlineLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="relative z-10 font-medium text-foreground underline underline-offset-2">
      {children}
    </Link>
  );
}

export async function OverviewBody() {
  const [entityTotal, audits] = await Promise.all([readEntityTotal(), readAudits()]);
  const now = requestTime();
  const steps = gettingStartedSteps(
    entityTotal.ok ? entityTotal.data : null,
    audits.ok ? audits.data.length : null,
  );
  const allDone = steps.every((step) => step.state === "done");

  return (
    <div className="space-y-6">
      {allDone ? null : <GettingStarted steps={steps} />}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Entities"
          href="/entities"
          value={entityTotal.ok ? formatCount(entityTotal.data) : ""}
          caption="Documents and their chunks"
          error={failure(entityTotal)}
        />
        <QueriesCard audits={audits} now={now} />
        <Suspense fallback={<CardFallback title="Relationships to review" size="stat" />}>
          <CandidatesCard />
        </Suspense>
        <Suspense fallback={<CardFallback title="Connectors" size="stat" />}>
          <ConnectorsCard />
        </Suspense>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <ActivityChartCard audits={audits} now={now} />
        <Suspense fallback={<CardFallback title="Entities by source" size="panel" />}>
          <SourcesCard />
        </Suspense>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <RecentQueriesCard audits={audits} now={now} />
        <Suspense fallback={<CardFallback title="Recent ingestion runs" size="panel" />}>
          <RunsCard now={now} />
        </Suspense>
      </div>
    </div>
  );
}

function QueriesCard({ audits, now }: { audits: Read<AuditRow[]>; now: number }) {
  const count = audits.ok ? countQueries(audits.data, now) : null;
  return (
    <StatCard
      label="Queries, last 7 days"
      href="/queries"
      value={count ? formatQueryCount(count) : ""}
      caption={
        count?.capped
          ? `More than the overview reads; see Queries`
          : "Questions from AI tools and the API"
      }
      error={failure(audits)}
    />
  );
}

async function CandidatesCard() {
  const read = await readCandidateTotal();
  return (
    <StatCard
      label="Relationships to review"
      href="/graph?tab=candidates"
      value={read.ok ? formatCount(read.data) : ""}
      caption="Suggested by the graph extractor, waiting for review"
      error={failure(read)}
    />
  );
}

async function ConnectorsCard() {
  const read = await readConnectors();
  const value = read.ok
    ? `${formatCount(read.data.filter((c) => c.supported).length)} of ${formatCount(read.data.length)} available`
    : "";
  return (
    <StatCard
      label="Connectors"
      href="/ingestion"
      value={value}
      caption="Ways to bring content in"
      error={failure(read)}
    />
  );
}

function ActivityChartCard({ audits, now }: { audits: Read<AuditRow[]>; now: number }) {
  const activity = audits.ok ? bucketQueriesByDay(audits.data, now) : null;
  const description = !activity
    ? "Audited queries per day, UTC"
    : activity.capped && activity.coveredFrom
      ? `Back to ${formatLongDay(activity.coveredFrom)}, UTC: the overview reads the newest ${OVERVIEW_AUDIT_LIMIT} queries`
      : activity.total === 0
        ? "No questions in the last 14 days"
        : "Audited queries per day, in UTC";
  return (
    <BreakdownCard
      title="Query activity, last 14 days"
      href="/queries"
      description={description}
      summary={activity ? describeActivity(activity) : undefined}
      error={failure(audits)}
    >
      <BarChart
        data={(activity?.days ?? []).map((day) => ({ day: day.label, queries: day.queries }))}
        index="day"
        categories={["queries"]}
        colors={["chart-1"]}
        className="h-52"
        showLegend={false}
        allowDecimals={false}
      />
    </BreakdownCard>
  );
}

function RecentQueriesCard({ audits, now }: { audits: Read<AuditRow[]>; now: number }) {
  const items: ActivityItem[] = audits.ok
    ? audits.data.slice(0, ROWS).map((row) => ({
        id: String(row.id),
        href: `/queries/${row.id}`,
        time: row.created_at,
        timeLabel: formatRelativeTime(row.created_at, now),
        timeTitle: formatAbsoluteUtc(row.created_at),
        lead: row.principal,
        text: row.query,
        status:
          row.outcome === "ok"
            ? { tone: "success" as const, label: "OK" }
            : { tone: "danger" as const, label: "Error" },
      }))
    : [];
  return (
    <ActivityList
      title="Recent queries"
      href="/queries"
      caption="The newest questions asked through MCP or the API"
      items={items}
      empty={{ message: "No questions yet", href: "/help#connect", linkLabel: "Connect a tool" }}
      viewAll={{ href: "/queries", label: "View all" }}
      error={failure(audits)}
    />
  );
}

const RUN_STATUS: Record<IngestionRun["status"], { tone: ActivityTone; label: string }> = {
  queued: { tone: "pending", label: "Queued" },
  running: { tone: "pending", label: "Running" },
  succeeded: { tone: "success", label: "Succeeded" },
  failed: { tone: "danger", label: "Failed" },
  interrupted: { tone: "neutral", label: "Interrupted" },
};

async function SourcesCard() {
  const read = await readEntitySources();
  const ranked = read.ok ? rankSources(read.data, ROWS) : null;
  return (
    <RankedList
      title="Entities by source"
      href="/entities"
      caption="Entities you can see, per source"
      items={ranked?.items ?? []}
      more={ranked && ranked.more > 0 ? formatMoreSources(ranked.more) : undefined}
      emptyMessage={
        <p>
          Nothing ingested yet. <InlineLink href="/ingestion#run-now">Run an ingestion</InlineLink>
        </p>
      }
      error={failure(read)}
    />
  );
}

async function RunsCard({ now }: { now: number }) {
  const read = await readRecentRuns();
  const items: ActivityItem[] = read.ok
    ? [...read.data]
        .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at))
        .slice(0, ROWS)
        .map((run) => ({
          id: run.run_id,
          time: run.started_at,
          timeLabel: formatRelativeTime(run.started_at, now),
          timeTitle: formatAbsoluteUtc(run.started_at),
          text: run.repo ?? run.source ?? run.connector,
          status: RUN_STATUS[run.status] ?? { tone: "neutral" as const, label: run.status },
        }))
    : [];
  return (
    <ActivityList
      title="Recent ingestion runs"
      href="/ingestion"
      caption="Since ingestion last started"
      items={items}
      empty={{ message: "No runs since ingestion started", href: "/ingestion#run-now", linkLabel: "Run an ingestion" }}
      viewAll={{ href: "/ingestion", label: "Ingestion" }}
      error={failure(read)}
    />
  );
}

/** The outer boundary's fallback: the grid's frame at its final heights (design D1). */
export function OverviewSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true">
      <span className="sr-only">Loading…</span>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {["Entities", "Queries, last 7 days", "Relationships to review", "Connectors"].map((title) => (
          <CardFallback key={title} title={title} size="stat" />
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <CardFallback title="Query activity, last 14 days" size="panel" />
        <CardFallback title="Entities by source" size="panel" />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <CardFallback title="Recent queries" size="panel" />
        <CardFallback title="Recent ingestion runs" size="panel" />
      </div>
    </div>
  );
}
