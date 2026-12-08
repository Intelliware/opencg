import { ScrollText } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { QueryRow } from "@/components/QueryRow";
import { Button } from "@/components/ui/button";
import { listRecentAudits } from "@/lib/api";
import { PAGES } from "@/lib/pages";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.queries.title };

export default async function QueriesPage() {
  const rows = await listRecentAudits(100);

  return (
    <>
      <PageHeader
        title={PAGES.queries.title}
        description={`Most recent ${rows.length} audited retrievals from the pipeline. Click a row to see the full audit record and the assembled context.`}
      />

      {rows.length === 0 ? (
        <EmptyState
          icon={ScrollText}
          title="No queries yet"
          description="Each retrieval an AI tool makes through openCG is audited and listed here. Ingest a repository, then connect a tool."
        >
          <Button asChild>
            <Link href="/ingestion#run-now">Ingest a repository</Link>
          </Button>
          <Button variant="outline" asChild>
            <Link href="/help#connect">Connect an AI tool</Link>
          </Button>
        </EmptyState>
      ) : (
        // The rows have fixed tracks wider than a phone: they scroll here, not the page.
        <div className="overflow-x-auto rounded-md border">
          <div className="min-w-[50rem]">
            {rows.map((r) => (
              <QueryRow
                key={r.id}
                id={r.id}
                created_at={r.created_at}
                principal={r.principal}
                tool={r.tool}
                query={r.query}
                tokens_in={r.tokens_in}
                tokens_out={r.tokens_out}
                latency_ms={r.latency_ms}
                outcome={r.outcome}
                estimated_cost_usd={r.estimated_cost_usd}
                usage_by_provider={r.usage_by_provider}
              />
            ))}
          </div>
        </div>
      )}
    </>
  );
}
