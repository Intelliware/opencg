import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { KindBadge } from "@/components/KindBadge";
import { KindDirectory } from "@/components/KindDirectory";
import { KindSheet } from "@/components/KindSheet";
import { KindTree } from "@/components/KindTree";
import { OntologyConceptRow } from "@/components/OntologyConceptRow";
import { PageHeader } from "@/components/PageHeader";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { listConceptsByKind, listKinds } from "@/lib/api";
import { authMode } from "@/lib/auth/config";
import { currentSession } from "@/lib/auth/request";
import { ConceptPanelProvider } from "@/lib/concept-panel";
import { DEFAULT_CONCEPT_STATE as DEFAULT_STATE, groupConceptsByKind, kindTree, ontologyHref } from "@/lib/ontology";
import { PAGES } from "@/lib/pages";
import { cn } from "@/lib/utils";
import { OntologyConceptPanel } from "./OntologyConceptPanel";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.ontology.title };

const PAGE_SIZE = 50;
const STATE_TABS = [
  { state: DEFAULT_STATE, label: "Confirmed and candidate" },
  { state: "confirmed", label: "Confirmed" },
  { state: "candidate", label: "Candidate" },
];

interface PageProps {
  searchParams: Promise<{ kind?: string; q?: string; state?: string; offset?: string }>;
}

function parseState(value: string | undefined): string {
  return STATE_TABS.some((t) => t.state === value) ? (value as string) : DEFAULT_STATE;
}

function parseOffset(value: string | undefined): number {
  const n = Number(value);
  return Number.isInteger(n) && n > 0 ? n : 0;
}

export default async function OntologyPage({ searchParams }: PageProps) {
  const params = await searchParams;
  const q = params.q?.trim() || undefined;
  const state = parseState(params.state);
  const offset = parseOffset(params.offset);
  const unkinded = params.kind === "unkinded";
  const kindId = params.kind && !unkinded ? params.kind : undefined;

  const kindsRead = await listKinds();
  if (kindsRead.status === "policy_unavailable") {
    return (
      <>
        <PageHeader {...PAGES.ontology} />
        <PolicyUnavailable />
      </>
    );
  }
  const kinds = kindsRead.status === "ok" ? kindsRead.data.items : [];
  const tree = kindTree(kinds);
  const selected = kindId ? kinds.find((k) => k.kind_id === kindId) : undefined;
  // A kind this caller can't see reads like one that doesn't exist (design D10).
  if (kindId && !selected) notFound();

  const wantsConcepts = Boolean(q || selected || unkinded);
  const conceptsRead = wantsConcepts
    ? await listConceptsByKind({ kindId: q ? undefined : selected?.kind_id, unkinded: !q && unkinded, search: q, state, limit: PAGE_SIZE, offset })
    : null;
  if (conceptsRead?.status === "policy_unavailable") {
    return (
      <>
        <PageHeader {...PAGES.ontology} />
        <PolicyUnavailable />
      </>
    );
  }
  if (conceptsRead?.status === "missing") notFound();
  const concepts = conceptsRead?.status === "ok" ? conceptsRead.data : null;

  const open = authMode() === "none";
  const session = open ? null : await currentSession();
  const canWrite = open || (session?.roles.includes("admin") ?? false);

  const label = q ? "Search results" : selected ? selected.name : unkinded ? "Unkinded" : "All kinds";
  const base = { kind: params.kind, q, state };
  const treeNav = <KindTree tree={tree} selectedKindId={selected?.kind_id} unkindedSelected={unkinded} />;
  const groups = q && concepts ? groupConceptsByKind(concepts.items, kinds) : [];

  return (
    <ConceptPanelProvider>
      <PageHeader
        {...PAGES.ontology}
        actions={
          <Button asChild variant="outline" size="sm">
            <Link href="/ontology/kinds">Review kinds</Link>
          </Button>
        }
      />
      <div className="grid gap-x-6 md:grid-cols-[16rem_minmax(0,1fr)]">
        <aside aria-label="Find and browse" className="hidden space-y-3 md:block">
          <SearchForm q={q} state={state} />
          {treeNav}
        </aside>
        <div className="min-w-0">
          <div className="md:hidden">
            <SearchForm q={q} state={state} />
          </div>
          <KindSheet label={label}>{treeNav}</KindSheet>
          {selected ? (
            <section aria-labelledby="ontology-selected" className="mb-3">
              <h2 id="ontology-selected" className="text-lg font-semibold">
                <KindBadge kind={selected} />
              </h2>
              {selected.definition ? <p className="mt-0.5 break-words text-sm text-fg-muted">{selected.definition}</p> : null}
              <p className="mt-1 text-sm">
                <Link href={`/ontology/kinds/${encodeURIComponent(selected.kind_id)}`}>Open kind page</Link>
              </p>
            </section>
          ) : unkinded ? (
            <h2 className="mb-3 text-lg font-semibold">Unkinded</h2>
          ) : q ? (
            <h2 className="mb-3 text-lg font-semibold break-words">Results for “{q}”</h2>
          ) : null}

          {wantsConcepts ? (
            <nav aria-label="Concept states" className="mb-3 flex flex-wrap gap-2 text-sm">
              {STATE_TABS.map((tab) => (
                <Link
                  key={tab.state}
                  href={ontologyHref({ ...base, state: tab.state })}
                  aria-current={tab.state === state ? "page" : undefined}
                  className={cn("rounded-md border px-2.5 py-1 text-foreground no-underline hover:bg-accent/50", tab.state === state && "bg-accent font-medium")}
                >
                  {tab.label}
                </Link>
              ))}
            </nav>
          ) : null}

          {!wantsConcepts ? (
            <section aria-labelledby="ontology-directory">
              <h2 id="ontology-directory" className="mb-2 text-lg font-semibold">
                Kinds
              </h2>
              <KindDirectory kinds={tree.map((n) => n.kind)} />
            </section>
          ) : concepts && concepts.items.length ? (
            q ? (
              groups.map((group) => (
                <section key={group.kind?.kind_id ?? "unkinded"} aria-label={group.kind?.name ?? "Unkinded"} className="mb-4">
                  <h3 className="mb-1 text-sm font-medium">{group.kind ? <KindBadge kind={group.kind} /> : "Unkinded"}</h3>
                  <div className="rounded-md border border-b-0">
                    {group.concepts.map((c) => <OntologyConceptRow key={c.concept_id} concept={c} />)}
                  </div>
                </section>
              ))
            ) : (
              <div className="rounded-md border border-b-0">
                {concepts.items.map((c) => <OntologyConceptRow key={c.concept_id} concept={c} />)}
              </div>
            )
          ) : (
            <p className="text-sm text-fg-muted">{q ? "No concepts to show for this search" : "No concepts to show for this kind"}</p>
          )}

          {concepts && (offset > 0 || concepts.has_more) ? (
            <nav aria-label="Pages" className="mt-3 flex justify-between text-sm">
              {offset > 0 ? <Link href={ontologyHref({ ...base, offset: Math.max(offset - PAGE_SIZE, 0) })}>‹ Previous page</Link> : <span />}
              {concepts.has_more ? <Link href={ontologyHref({ ...base, offset: offset + PAGE_SIZE })}>Next page ›</Link> : null}
            </nav>
          ) : null}
        </div>
      </div>
      <OntologyConceptPanel canWrite={canWrite} kinds={kinds} />
    </ConceptPanelProvider>
  );
}

function SearchForm({ q, state }: { q?: string; state: string }) {
  return (
    <form role="search" className="flex gap-2">
      {state !== DEFAULT_STATE ? <input type="hidden" name="state" value={state} /> : null}
      <Input name="q" type="search" aria-label="Find in ontology" data-page-search placeholder="Find in ontology" defaultValue={q ?? ""} className="min-w-0 flex-1" />
      <Button variant="secondary">Search</Button>
    </form>
  );
}
