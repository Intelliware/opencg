import { describe, expect, it } from "vitest";

import {
  OVERVIEW_AUDIT_LIMIT,
  bucketQueriesByDay,
  countQueries,
  describeActivity,
  describeFailure,
  formatMoreSources,
  formatQueryCount,
  formatRelativeTime,
  gettingStartedSteps,
  rankSources,
} from "./overview-stats";

const NOW = Date.parse("2026-12-18T12:00:00Z");
const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const rowsAt = (...agesMs: number[]) => agesMs.map((age) => ({ created_at: new Date(NOW - age).toISOString() }));
/** `n` rows spread evenly from now back to `spanMs`. */
const spread = (n: number, spanMs: number) => rowsAt(...Array.from({ length: n }, (_, i) => (i * spanMs) / n));

describe("countQueries", () => {
  it("is exact when the oldest row read is older than the window", () => {
    const rows = rowsAt(HOUR, 2 * DAY, 6 * DAY, 8 * DAY);
    expect(countQueries(rows, NOW)).toEqual({ count: 3, capped: false });
    expect(formatQueryCount({ count: 3, capped: false })).toBe("3");
  });

  it("is exact below the cap even when every row is inside the window", () => {
    expect(countQueries(rowsAt(HOUR, DAY), NOW)).toEqual({ count: 2, capped: false });
  });

  it("shows 200+ when all 200 rows are inside the week", () => {
    const rows = spread(OVERVIEW_AUDIT_LIMIT, 3 * DAY);
    const result = countQueries(rows, NOW);
    expect(result).toEqual({ count: 200, capped: true });
    expect(formatQueryCount(result)).toBe("200+");
  });

  it("is exact when the cap is reached but older rows prove the week is complete", () => {
    const rows = [...spread(OVERVIEW_AUDIT_LIMIT - 1, 3 * DAY), ...rowsAt(9 * DAY)];
    expect(countQueries(rows, NOW)).toEqual({ count: 199, capped: false });
  });

  it("is zero for no rows", () => {
    expect(formatQueryCount(countQueries([], NOW))).toBe("0");
  });
});

describe("bucketQueriesByDay", () => {
  it("gives every one of the 14 UTC days a bar, zero days included", () => {
    const { days, total, capped } = bucketQueriesByDay(rowsAt(HOUR, 2 * DAY), NOW);
    expect(days).toHaveLength(14);
    expect(days[0].date).toBe("2026-12-05");
    expect(days[13]).toMatchObject({ date: "2026-12-18", label: "18 Dec", queries: 1 });
    expect(days.find((d) => d.date === "2026-12-16")?.queries).toBe(1);
    expect(days.filter((d) => d.queries === 0)).toHaveLength(12);
    expect(total).toBe(2);
    expect(capped).toBe(false);
  });

  it("buckets by UTC day, not the server's zone", () => {
    const rows = [{ created_at: "2026-12-17T23:59:59Z" }, { created_at: "2026-12-18T00:00:00Z" }];
    const { days } = bucketQueriesByDay(rows, NOW);
    expect(days.find((d) => d.date === "2026-12-17")?.queries).toBe(1);
    expect(days.find((d) => d.date === "2026-12-18")?.queries).toBe(1);
  });

  it("ignores rows older than the window", () => {
    expect(bucketQueriesByDay(rowsAt(20 * DAY), NOW).total).toBe(0);
  });

  it("starts at the oldest fully covered day when the read is capped", () => {
    // 200 rows back to 4 days ago (2026-12-14 12:00): that day is partial.
    const { days, capped, coveredFrom } = bucketQueriesByDay(spread(OVERVIEW_AUDIT_LIMIT, 4 * DAY), NOW);
    expect(capped).toBe(true);
    expect(coveredFrom).toBe("2026-12-15");
    expect(days[0].date).toBe("2026-12-15");
    expect(days).toHaveLength(4);
  });

  it("never starts after today", () => {
    const { days, coveredFrom } = bucketQueriesByDay(spread(OVERVIEW_AUDIT_LIMIT, HOUR), NOW);
    expect(coveredFrom).toBe("2026-12-18");
    expect(days.map((d) => d.date)).toEqual(["2026-12-18"]);
  });

  it("covers the whole window when the cap is reached but older rows exist", () => {
    const rows = [...spread(OVERVIEW_AUDIT_LIMIT - 1, 3 * DAY), ...rowsAt(20 * DAY)];
    const result = bucketQueriesByDay(rows, NOW);
    expect(result.capped).toBe(false);
    expect(result.days).toHaveLength(14);
  });
});

describe("describeActivity", () => {
  it("names the busiest day for a screen reader", () => {
    const rows = [
      ...rowsAt(HOUR),
      ...rowsAt(2 * DAY, 2 * DAY + HOUR, 2 * DAY + 2 * HOUR),
    ];
    expect(describeActivity(bucketQueriesByDay(rows, NOW))).toBe(
      "4 queries in the last 14 days; the busiest day was 16 December with 3.",
    );
  });

  it("says so when there is nothing, and when the read is capped", () => {
    expect(describeActivity(bucketQueriesByDay([], NOW))).toBe("No queries in the last 14 days.");
    expect(describeActivity(bucketQueriesByDay(spread(OVERVIEW_AUDIT_LIMIT, 4 * DAY), NOW))).toMatch(
      /^\d+ queries since 15 December; the busiest day was/,
    );
  });
});

describe("rankSources", () => {
  const counts = [
    { source: "b", count: 10 },
    { source: "git", count: 7573 },
    { source: "a", count: 10 },
    { source: "c", count: 4 },
    { source: "d", count: 3 },
    { source: "e", count: 2 },
    { source: "f", count: 1 },
  ];

  it("ranks the counts it is given and says how many it left out", () => {
    const { items, more } = rankSources(counts);
    expect(items.map((i) => [i.label, i.value])).toEqual([
      ["git", 7573],
      ["a", 10],
      ["b", 10],
      ["c", 4],
      ["d", 3],
    ]);
    expect(items[0].href).toBe("/entities?source=git");
    expect(more).toBe(2);
    expect(formatMoreSources(more)).toBe("and 2 more sources");
    expect(formatMoreSources(1)).toBe("and 1 more source");
  });

  it("uses the given totals, not a page of rows", () => {
    // A 200-row page would have counted 200; the visible total is what is shown.
    expect(rankSources([{ source: "git", count: 7573 }]).items[0].value).toBe(7573);
    expect(rankSources([]).more).toBe(0);
  });

  it("encodes source names in links", () => {
    expect(rankSources([{ source: "a b/c", count: 1 }]).items[0].href).toBe("/entities?source=a%20b%2Fc");
  });
});

describe("formatRelativeTime", () => {
  const ago = (ms: number) => new Date(NOW - ms).toISOString();
  it("reads from the given now", () => {
    expect(formatRelativeTime(ago(10_000), NOW)).toBe("just now");
    expect(formatRelativeTime(ago(2 * 60_000), NOW)).toBe("2m ago");
    expect(formatRelativeTime(ago(3 * HOUR), NOW)).toBe("3h ago");
    expect(formatRelativeTime(ago(5 * DAY), NOW)).toBe("5d ago");
    expect(formatRelativeTime(ago(40 * DAY), NOW)).toBe("8 Nov 2026");
  });

  it("treats a timestamp slightly in the future as just now", () => {
    expect(formatRelativeTime(new Date(NOW + 5000).toISOString(), NOW)).toBe("just now");
  });
});

describe("describeFailure", () => {
  it("names the service", () => {
    expect(describeFailure("ingestion", "unreachable")).toBe("Ingestion didn't answer.");
    expect(describeFailure("pipeline", "error")).toBe("The pipeline answered with an error.");
    expect(describeFailure("pipeline", "timeout")).toBe("The pipeline didn't answer in time.");
  });
});

describe("gettingStartedSteps", () => {
  it("ticks steps from the catalogue and the audit log", () => {
    expect(gettingStartedSteps(0, 0).map((s) => s.state)).toEqual(["todo", "todo"]);
    expect(gettingStartedSteps(7573, 0).map((s) => s.state)).toEqual(["done", "todo"]);
    expect(gettingStartedSteps(7573, 1).map((s) => s.state)).toEqual(["done", "done"]);
  });

  it("says unknown, not todo, when a read failed", () => {
    expect(gettingStartedSteps(null, 3).map((s) => s.state)).toEqual(["unknown", "done"]);
  });

  it("links into the admin UI", () => {
    expect(gettingStartedSteps(0, 0).map((s) => s.href)).toEqual(["/ingestion#run-now", "/help#connect"]);
  });
});
