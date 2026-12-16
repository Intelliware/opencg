import type { ConceptListItem, EdgeSort } from "@opencg/shared";
import { Waypoints } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { ConceptRow } from "@/components/ConceptRow";
import { EmptyState } from "@/components/EmptyState";
import { GraphTabs, graphTabOf, type GraphTab } from "@/components/GraphTabs";
import { ListPager } from "@/components/ListPager";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { PageHeader } from "@/components/PageHeader";
import { VocabRow } from "@/components/VocabRow";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { VocabCreateForm } from "./GraphActions";
import type { CandidateFilterValues } from "@/components/CandidateFilters";
import { CandidateReview } from "./CandidateReview";
import { GraphWorkspace } from "./GraphWorkspace";
import { CANDIDATE_SEED_NOTE, pickMapSeed } from "./map-seed";
import { listGraphConcepts, listGraphEdges, listGraphVocabulary } from "@/lib/api";
import { authMode } from "@/lib/auth/config";
import { currentSession } from "@/lib/auth/request";
import { ConceptPanelProvider } from "@/lib/concept-panel";
import { PAGE_SIZE, pageOffset, parsePage } from "@/lib/paging";
import { PolicyUnavailableError } from "@/lib/policy";
import { PAGES } from "@/lib/pages";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.graph.title };

type GraphParams = {
  tab?: string;
  concept_id?: string;
  concept?: string;
  search?: string;
  focus?: string;
  community?: string;
  depth?: string;
  candidates?: string;
  page?: string;
  type?: string;
  document?: string;
  extractor?: string;
  sort?: string;
};

const EDGE_SORTS: readonly EdgeSort[] = ["document", "confidence", "newest", "type"];

function candidateFilters(params: GraphParams): CandidateFilterValues {
  return {
    type: params.type || undefined,
    document: params.document || undefined,
    extractor: params.extractor || undefined,
    sort: EDGE_SORTS.find((sort) => sort === params.sort) ?? "document",
  };
}

/** The active view's content; only its data is read. */
async function readView(tab: GraphTab, params: GraphParams, page: number) {
  const offset = pageOffset(page);
  switch (tab) {
    case "concepts":
      return { tab, concepts: await listGraphConcepts({ state: "confirmed,candidate", search: params.search, limit: PAGE_SIZE, offset }) } as const;
    case "candidates": {
      const filters = candidateFilters(params);
      const [candidates, vocabulary] = await Promise.all([
        listGraphEdges({
          state: "candidate",
          type: filters.type,
          document_id: filters.document,
          extractor_version: filters.extractor,
          sort: filters.sort,
          include: "facets",
          limit: PAGE_SIZE,
          offset,
        }),
        listGraphVocabulary(),
      ]);
      return { tab, candidates, vocabulary } as const;
    }
    case "vocabulary":
      return { tab, vocabulary: await listGraphVocabulary() } as const;
    case "map":
      return { tab, seed: params.focus || params.community ? null : await pickMapSeed() } as const;
  }
}

function NoRelationships({ concepts }: { concepts: readonly ConceptListItem[] }) {
  return (
    <EmptyState
      icon={Waypoints}
      title="No relationships yet"
      description={
        <>
          Start the map from one of these concepts, or browse them all on the{" "}
          <Link href="/graph?tab=concepts" className="underline underline-offset-2">
            Concepts tab
          </Link>
          .
        </>
      }
    >
      <ul aria-label="Concepts to start from" className="flex flex-wrap justify-center gap-2">
        {concepts.map((concept) => (
          <li key={concept.concept_id}>
            <Button asChild variant="outline" size="sm">
              <Link href={`/graph?tab=map&focus=${encodeURIComponent(concept.concept_id)}`}>{concept.name}</Link>
            </Button>
          </li>
        ))}
      </ul>
    </EmptyState>
  );
}

export default async function GraphPage({ searchParams }: { searchParams: Promise<GraphParams> }) {
  const params = await searchParams;
  const tab = graphTabOf(params);
  const page = parsePage(params.page);
  const open = authMode() === "none";
  const session = open ? null : await currentSession();
  const canWrite = open || (session?.roles.includes("admin") ?? false);
  const depth = Math.min(Math.max(Number(params.depth) || 2, 1), 3);
  const includeCandidates = params.candidates === "1";
  let view;
  try {
    view = await readView(tab, params, page);
  } catch (error) {
    if (!(error instanceof PolicyUnavailableError)) throw error;
    view = null;
  }
  if (!view) {
    return (
      <>
        <PageHeader {...PAGES.graph} />
        <GraphTabs tab={tab}>
          <PolicyUnavailable />
        </GraphTabs>
      </>
    );
  }
  const seed = view.tab === "map" ? view.seed : null;
  const seedFocus = seed?.kind === "focus" ? seed : null;
  return (
    <ConceptPanelProvider>
      <PageHeader {...PAGES.graph} />
      <GraphWorkspace
        tab={tab}
        canWrite={canWrite}
        initialCommunity={params.community || null}
        explorer={{
          initialFocus: params.focus || params.community || seedFocus?.conceptId || null,
          initialDepth: depth,
          initialCandidates: includeCandidates || (seedFocus?.candidates ?? false),
        }}
        mapNote={seedFocus?.candidates ? CANDIDATE_SEED_NOTE : null}
        mapStart={seed?.kind === "no-relationships" ? <NoRelationships concepts={seed.concepts} /> : null}
      >
        {view.tab === "candidates" ? (
          <div className="space-y-3">
            <h2 className="text-lg font-semibold">Candidate relationships</h2>
            <CandidateReview
              key={JSON.stringify([params.type, params.document, params.extractor, params.sort, page])}
              items={view.candidates.items}
              facets={view.candidates.facets}
              page={page}
              hasMore={view.candidates.has_more ?? false}
              filters={candidateFilters(params)}
              vocabulary={view.vocabulary}
              canWrite={canWrite}
            />
          </div>
        ) : view.tab === "vocabulary" ? (
          <div>
            <h2 className="mb-2 text-lg font-semibold">Vocabulary</h2>
            <VocabCreateForm />
            <div className="overflow-x-auto">
              <div className="min-w-[36rem]">
                {view.vocabulary.map((item) => <VocabRow key={item.name} item={item} />)}
              </div>
            </div>
          </div>
        ) : view.tab === "concepts" ? (
          <div className="space-y-3">
            <h2 className="text-lg font-semibold">Concepts</h2>
            <form className="flex flex-wrap gap-2">
              <input type="hidden" name="tab" value="concepts" />
              <Input name="search" aria-label="Search concepts" data-page-search placeholder="Search concepts" defaultValue={params.search || ""} className="min-w-0 flex-1 basis-48 sm:max-w-xs" />
              <Button variant="secondary">Search</Button>
            </form>
            {view.concepts.items.length ? (
              <div className="overflow-x-auto">
                <div className="min-w-[28rem]">
                  {view.concepts.items.map((concept) => <ConceptRow key={concept.concept_id} concept={concept} />)}
                </div>
              </div>
            ) : page === 1 ? <p className="text-sm text-muted-foreground">No concepts.</p> : null}
            <ListPager
              path="/graph"
              params={{ tab: "concepts", search: params.search }}
              page={page}
              count={view.concepts.items.length}
              hasMore={view.concepts.has_more ?? false}
              noun="concepts"
            />
          </div>
        ) : null}
      </GraphWorkspace>
    </ConceptPanelProvider>
  );
}
