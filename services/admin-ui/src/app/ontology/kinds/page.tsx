import type { Metadata } from "next";
import Link from "next/link";

import { PageHeader } from "@/components/PageHeader";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { listConceptsByKind, listKinds } from "@/lib/api";
import { ConceptPanelProvider } from "@/lib/concept-panel";
import { PAGES } from "@/lib/pages";
import { cn } from "@/lib/utils";
import { KindReviewList } from "../KindActions";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.kinds.title };

const TABS = [
  { value: "candidate", label: "Candidates", state: "candidate" },
  { value: "confirmed", label: "Confirmed", state: "confirmed" },
  { value: "all", label: "All", state: "confirmed,candidate" },
];

/** The most kinds one page reads examples for. */
const MAX_KINDS = 50;

export default async function KindsPage({ searchParams }: { searchParams: Promise<{ state?: string; q?: string }> }) {
  const { state, q } = await searchParams;
  const needle = q?.trim().toLowerCase() ?? "";
  // Candidates are the default: they are what needs review.
  const tab = TABS.find((t) => t.value === state) ?? TABS[0];
  const crumbs = [{ label: "Ontology", href: "/ontology" }, { label: PAGES.kinds.title }];
  const read = await listKinds(tab.state);
  if (read.status === "policy_unavailable") {
    return (
      <>
        <PageHeader {...PAGES.kinds} breadcrumbs={crumbs} />
        <PolicyUnavailable />
      </>
    );
  }
  // The parent picker and the merge target need every visible kind, whatever tab is open.
  const everyRead = tab.state === "confirmed,candidate" ? read : await listKinds("confirmed,candidate");
  const allKinds = everyRead.status === "ok" ? everyRead.data.items : [];
  const kinds = (read.status === "ok" ? read.data.items : [])
    .filter((kind) => !needle || kind.name.toLowerCase().includes(needle))
    .slice(0, MAX_KINDS);
  // The first three visible concepts of each kind, read with the row.
  const examples = await Promise.all(
    kinds.map(async (kind) => {
      const concepts = await listConceptsByKind({ kindId: kind.kind_id, limit: 3 });
      return concepts.status === "ok" ? concepts.data.items.map((c) => ({ concept_id: c.concept_id, name: c.name })) : [];
    }),
  );
  return (
    <ConceptPanelProvider>
      <PageHeader {...PAGES.kinds} breadcrumbs={crumbs} />
      <form role="search" className="mb-3 flex gap-2">
        {tab.value !== "candidate" ? <input type="hidden" name="state" value={tab.value} /> : null}
        <Input name="q" type="search" aria-label="Find a kind" data-page-search placeholder="Find a kind" defaultValue={q ?? ""} className="min-w-0 flex-1 sm:max-w-xs" />
        <Button variant="secondary">Search</Button>
      </form>
      <nav aria-label="Kind states" className="mb-3 flex flex-wrap gap-2 text-sm">
        {TABS.map((item) => (
          <Link
            key={item.value}
            href={item.value === "candidate" ? "/ontology/kinds" : `/ontology/kinds?state=${item.value}`}
            aria-current={item.value === tab.value ? "page" : undefined}
            className={cn("rounded-md border px-2.5 py-1 text-foreground no-underline hover:bg-accent/50", item.value === tab.value && "bg-accent font-medium")}
          >
            {item.label}
          </Link>
        ))}
      </nav>
      {kinds.length ? (
        <KindReviewList kinds={kinds} allKinds={allKinds} examples={examples} />
      ) : (
        <p className="text-sm text-fg-muted">No kinds to show</p>
      )}
    </ConceptPanelProvider>
  );
}
