// The overview's pure helpers (design D2, D3): counting, bucketing, ranking and
// time formatting. No I/O and no clock of their own; callers pass `now`, so a
// server component formats everything once and the client never re-renders it.

import type { AuditRow } from "@/lib/api";

/** How many of the newest audit rows the overview reads. A cap, not a total. */
export const OVERVIEW_AUDIT_LIMIT = 200;
export const QUERY_WINDOW_DAYS = 7;
export const ACTIVITY_WINDOW_DAYS = 14;

const DAY_MS = 86_400_000;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_LONG = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

/** A number as the overview shows it: grouped, and the same on every render. */
export function formatCount(value: number): string {
  return value.toLocaleString("en-CA");
}

function startOfUtcDay(ms: number): number {
  return Math.floor(ms / DAY_MS) * DAY_MS;
}

function times(rows: readonly Pick<AuditRow, "created_at">[]): number[] {
  return rows.map((row) => Date.parse(row.created_at)).filter((ms) => Number.isFinite(ms));
}

/** The read hit its cap, so there may be older rows it didn't return. */
function isFull(rows: readonly unknown[], limit: number): boolean {
  return rows.length >= limit;
}

export interface QueryCount {
  count: number;
  /** True when every row read is inside the window: the real count may be higher. */
  capped: boolean;
}

/**
 * Queries in the last `days` days among the newest `limit` rows. Exact when the
 * oldest row read is older than the window (every query in it was read);
 * otherwise a lower bound, shown as "200+".
 */
export function countQueries(
  rows: readonly Pick<AuditRow, "created_at">[],
  now: number,
  { days = QUERY_WINDOW_DAYS, limit = OVERVIEW_AUDIT_LIMIT }: { days?: number; limit?: number } = {},
): QueryCount {
  const since = now - days * DAY_MS;
  const stamps = times(rows);
  const count = stamps.filter((ms) => ms >= since).length;
  const capped = isFull(rows, limit) && stamps.length > 0 && Math.min(...stamps) >= since;
  return { count, capped };
}

/** "87", or "200+" when the count is a lower bound. */
export function formatQueryCount({ count, capped }: QueryCount): string {
  return `${formatCount(count)}${capped ? "+" : ""}`;
}

export interface DayBucket {
  /** The UTC day, `YYYY-MM-DD`. */
  date: string;
  /** Short axis label, `4 Dec`. */
  label: string;
  queries: number;
}

export interface QueryActivity {
  days: DayBucket[];
  /** Queries inside `days`. */
  total: number;
  capped: boolean;
  /** When capped, the first day drawn: the oldest day the read fully covers. */
  coveredFrom: string | null;
}

function isoDay(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

/** `4 Dec`, in UTC. */
export function formatShortDay(date: string): string {
  const [, month, day] = date.split("-").map(Number);
  return `${day} ${MONTHS[month - 1]}`;
}

/** `4 December`, in UTC. */
export function formatLongDay(date: string): string {
  const [, month, day] = date.split("-").map(Number);
  return `${day} ${MONTHS_LONG[month - 1]}`;
}

/**
 * Audited queries per UTC day for the last `days` days, every day included
 * (zero days too). When the read is capped inside the window, the older days
 * aren't fully covered, so the chart starts at the oldest day that is: the day
 * after the oldest row read (never later than today).
 */
export function bucketQueriesByDay(
  rows: readonly Pick<AuditRow, "created_at">[],
  now: number,
  { days = ACTIVITY_WINDOW_DAYS, limit = OVERVIEW_AUDIT_LIMIT }: { days?: number; limit?: number } = {},
): QueryActivity {
  const today = startOfUtcDay(now);
  let first = today - (days - 1) * DAY_MS;
  const stamps = times(rows);
  const capped = isFull(rows, limit) && stamps.length > 0 && Math.min(...stamps) >= first;
  let coveredFrom: string | null = null;
  if (capped) {
    first = Math.min(startOfUtcDay(Math.min(...stamps)) + DAY_MS, today);
    coveredFrom = isoDay(first);
  }
  const counts = new Map<string, number>();
  for (const ms of stamps) {
    if (ms < first || ms >= today + DAY_MS) continue;
    const day = isoDay(ms);
    counts.set(day, (counts.get(day) ?? 0) + 1);
  }
  const buckets: DayBucket[] = [];
  for (let ms = first; ms <= today; ms += DAY_MS) {
    const date = isoDay(ms);
    buckets.push({ date, label: formatShortDay(date), queries: counts.get(date) ?? 0 });
  }
  return { days: buckets, total: buckets.reduce((sum, b) => sum + b.queries, 0), capped, coveredFrom };
}

/** The sentence a screen reader gets in place of the chart. */
export function describeActivity(activity: QueryActivity, windowDays = ACTIVITY_WINDOW_DAYS): string {
  const span = activity.capped && activity.coveredFrom
    ? `since ${formatLongDay(activity.coveredFrom)}`
    : `in the last ${windowDays} days`;
  if (activity.total === 0) return `No queries ${span}.`;
  const busiest = activity.days.reduce((best, d) => (d.queries > best.queries ? d : best), activity.days[0]);
  const noun = activity.total === 1 ? "query" : "queries";
  return `${formatCount(activity.total)} ${noun} ${span}; the busiest day was ${formatLongDay(busiest.date)} with ${formatCount(busiest.queries)}.`;
}

export interface SourceRow {
  label: string;
  value: number;
  href: string;
}

/**
 * The top `limit` sources from the counts it's given (visible counts from the
 * pipeline, never a page of entities), and how many sources it left out.
 */
export function rankSources(
  counts: readonly { source: string; count: number }[],
  limit = 5,
): { items: SourceRow[]; more: number } {
  const sorted = [...counts].sort((a, b) => b.count - a.count || a.source.localeCompare(b.source));
  return {
    items: sorted.slice(0, limit).map(({ source, count }) => ({
      label: source,
      value: count,
      href: `/entities?source=${encodeURIComponent(source)}`,
    })),
    more: Math.max(sorted.length - limit, 0),
  };
}

/** "and 3 more sources" */
export function formatMoreSources(more: number): string {
  return `and ${formatCount(more)} more ${more === 1 ? "source" : "sources"}`;
}

/** `4 Dec 2026, 14:03 UTC`: the absolute time for a `title` and `<time>`. */
export function formatAbsoluteUtc(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const date = isoDay(d.getTime());
  const time = d.toISOString().slice(11, 16);
  return `${formatShortDay(date)} ${d.getUTCFullYear()}, ${time} UTC`;
}

/** "just now", "2m ago", "3h ago", "5d ago", then the date, relative to `now`. */
export function formatRelativeTime(iso: string, now: number): string {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return iso;
  const seconds = Math.floor((now - ms) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  const date = isoDay(ms);
  return `${formatShortDay(date)} ${new Date(ms).getUTCFullYear()}`;
}

/** What a failed read says in a card's error state, naming the service (design D5). */
export function describeFailure(service: "pipeline" | "ingestion", reason: "unreachable" | "error" | "timeout"): string {
  const name = service === "ingestion" ? "Ingestion" : "The pipeline";
  if (reason === "unreachable") return `${name} didn't answer.`;
  if (reason === "timeout") return `${name} didn't answer in time.`;
  return `${name} answered with an error.`;
}

export type StepState = "done" | "todo" | "unknown";

export interface GettingStartedStep {
  id: "add-repository" | "connect-tool";
  title: string;
  state: StepState;
  href: string;
  linkLabel: string;
}

/**
 * The getting-started checklist (design D7). A step is done from what's in the
 * catalogue and the audit log, never from the runs list (which empties when
 * ingestion restarts). `null` means the read failed: "couldn't check", never "not done".
 */
export function gettingStartedSteps(entityTotal: number | null, auditRows: number | null): GettingStartedStep[] {
  const state = (n: number | null): StepState => (n === null ? "unknown" : n > 0 ? "done" : "todo");
  return [
    {
      id: "add-repository",
      title: "Add a repository",
      state: state(entityTotal),
      href: "/ingestion#run-now",
      linkLabel: "Run an ingestion",
    },
    {
      id: "connect-tool",
      title: "Connect an AI tool and ask it a question",
      state: state(auditRows),
      href: "/help#connect",
      linkLabel: "Connect a tool",
    },
  ];
}
