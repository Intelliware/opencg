import type { Metadata } from "next";

import { EntityFilters } from "./EntityFilters";
import { EntityRow } from "@/components/EntityRow";
import { PageHeader } from "@/components/PageHeader";
import { listEntities } from "@/lib/api";
import { PAGES } from "@/lib/pages";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.entities.title };

interface PageProps {
  searchParams: Promise<{
    source?: string;
    classification?: string;
    freshness_state?: string;
    sort?: string;
    limit?: string;
    offset?: string;
  }>;
}

function num(v: string | undefined, fallback: number): number {
  if (!v) return fallback;
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}

export default async function EntitiesPage({ searchParams }: PageProps) {
  const params = await searchParams;
  const limit = Math.min(200, num(params.limit, 50));
  const offset = Math.max(0, num(params.offset, 0));
  const sort = params.sort === "quality" ? "quality" : undefined;
  const result = await listEntities({
    source: params.source,
    classification: params.classification,
    freshness_state: params.freshness_state,
    sort,
    limit,
    offset,
  });

  return (
    <>
      <PageHeader
        title={PAGES.entities.title}
        description={`${result.total} matching · showing ${result.items.length} (offset ${offset})`}
      />

      <EntityFilters
        source={params.source}
        classification={params.classification}
        freshnessState={params.freshness_state}
        sort={sort}
        limit={limit}
      />

      {result.items.length === 0 ? (
        <div className="rounded-md border border-dashed p-6 text-sm text-muted-foreground">
          No entities match. Try ingesting a repo from the{" "}
          <a href="/ingestion" className="text-primary underline-offset-4 hover:underline">
            ingestion page
          </a>
          .
        </div>
      ) : (
        // The rows have fixed tracks wider than a phone: they scroll here, not the page.
        <div className="overflow-x-auto rounded-md border">
          <div className="min-w-[45rem]">
            <div className="grid grid-cols-[1fr_80px_90px_90px_140px_50px] gap-3 border-b bg-muted px-3 py-2 text-[11px] font-semibold uppercase text-muted-foreground">
              <span>title / uri</span>
              <span>source</span>
              <span>class</span>
              <span>freshness</span>
              <span>updated</span>
              <span />
            </div>
            {result.items.map((e) => (
              <EntityRow key={e.entity_id} entity={e} />
            ))}
          </div>
        </div>
      )}

      <Pagination total={result.total} limit={limit} offset={offset} params={params} />
    </>
  );
}

function Pagination({
  total,
  limit,
  offset,
  params,
}: {
  total: number;
  limit: number;
  offset: number;
  params: Record<string, string | undefined>;
}) {
  const next = offset + limit;
  const prev = Math.max(0, offset - limit);
  const qs = (newOffset: number) => {
    const u = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v) u.set(k, v);
    }
    u.set("limit", String(limit));
    u.set("offset", String(newOffset));
    return u.toString();
  };

  if (total <= limit) return null;
  return (
    <nav aria-label="Pagination" className="mt-3 flex justify-between text-sm">
      <a
        href={offset > 0 ? `?${qs(prev)}` : undefined}
        className={
          offset > 0
            ? "text-primary underline-offset-4 hover:underline"
            : "text-muted-foreground"
        }
      >
        ← prev
      </a>
      <span className="text-muted-foreground">
        {offset + 1}–{Math.min(total, offset + limit)} of {total}
      </span>
      <a
        href={next < total ? `?${qs(next)}` : undefined}
        className={
          next < total
            ? "text-primary underline-offset-4 hover:underline"
            : "text-muted-foreground"
        }
      >
        next →
      </a>
    </nav>
  );
}
