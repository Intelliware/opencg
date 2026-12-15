import type { Metadata } from "next";

import { CandidateEdgeRow } from "@/components/CandidateEdgeRow";
import { ConceptRow } from "@/components/ConceptRow";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { PageHeader } from "@/components/PageHeader";
import { VocabRow } from "@/components/VocabRow";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { VocabCreateForm } from "./GraphActions";
import { GraphConceptPanel } from "./GraphConceptPanel";
import { GraphExplorer } from "./GraphExplorer";
import { listGraphConcepts, listGraphEdges, listGraphVocabulary } from "@/lib/api";
import { authMode } from "@/lib/auth/config";
import { currentSession } from "@/lib/auth/request";
import { ConceptPanelProvider } from "@/lib/concept-panel";
import { PolicyUnavailableError } from "@/lib/policy";
import { PAGES } from "@/lib/pages";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.graph.title };

const TABS = [
  { value: "map", label: "Map" },
  { value: "concepts", label: "Concepts" },
  { value: "candidates", label: "Candidate review" },
  { value: "vocabulary", label: "Vocabulary" },
];

function GraphTabs({ tab }: { tab: string }) {
  return (
    // The tabs scroll sideways on a phone rather than widening the page.
    <nav aria-label="Graph views" className="mb-4 max-w-full overflow-x-auto">
      <div className="inline-flex h-9 items-center justify-center rounded-lg bg-muted p-1 text-muted-foreground">
        {TABS.map((item) => (
          <a
            key={item.value}
            href={`/graph?tab=${item.value}`}
            className={cn(
              "inline-flex items-center justify-center whitespace-nowrap rounded-md px-3 py-1 text-sm font-medium transition-all hover:text-foreground",
              tab === item.value && "bg-background text-foreground shadow"
            )}
          >
            {item.label}
          </a>
        ))}
      </div>
    </nav>
  );
}

export default async function GraphPage({ searchParams }: { searchParams: Promise<{ tab?: string; concept_id?: string; concept?: string; search?: string; focus?: string; community?: string; depth?: string; candidates?: string }> }) {
  const params = await searchParams;
  // An old detail link (`concept_id`) opens the Concepts list with the panel open.
  const tab = params.concept_id ? "concepts" : params.tab || "map";
  const open = authMode() === "none";
  const session = open ? null : await currentSession();
  const canWrite = open || (session?.roles.includes("admin") ?? false);
  const depth = Math.min(Math.max(Number(params.depth) || 2, 1), 3);
  const includeCandidates = params.candidates === "1";
  let reads;
  try {
    reads = await Promise.all([
      listGraphConcepts({ state: "confirmed,candidate", search: params.search, limit: 50 }),
      listGraphEdges({ state: "candidate", limit: 50 }),
      listGraphVocabulary(),
    ]);
  } catch (error) {
    if (!(error instanceof PolicyUnavailableError)) throw error;
    reads = null;
  }
  if (!reads) {
    return (
      <>
        <PageHeader {...PAGES.graph} />
        <div className="space-y-4">
          <GraphTabs tab={tab} />
          <PolicyUnavailable />
        </div>
      </>
    );
  }
  const [concepts, candidates, vocabulary] = reads;
  return (
    <ConceptPanelProvider>
      <PageHeader {...PAGES.graph} />
      <GraphConceptPanel tab={tab} canWrite={canWrite} />
      <div className="space-y-4">
        <GraphTabs tab={tab} />
        {tab === "candidates" ? (
          <div>
            <h2 className="mb-2 text-lg font-semibold">Candidate review</h2>
            {candidates.items.length ? (
              <div className="overflow-x-auto">
                <div className="min-w-[40rem]">
                  {candidates.items.map((edge) => <CandidateEdgeRow key={edge.edge_id} edge={edge} evidenceEntityIds={edge.evidence_entity_ids} />)}
                </div>
              </div>
            ) : <p className="text-sm text-muted-foreground">No candidate edges.</p>}
          </div>
        ) : tab === "vocabulary" ? (
          <div>
            <h2 className="mb-2 text-lg font-semibold">Vocabulary</h2>
            <VocabCreateForm />
            <div className="overflow-x-auto">
              <div className="min-w-[36rem]">
                {vocabulary.map((item) => <VocabRow key={item.name} item={item} />)}
              </div>
            </div>
          </div>
        ) : tab === "map" ? (
          <div>
            <h2 className="mb-2 text-lg font-semibold">Map</h2>
            <GraphExplorer
              initialFocus={params.focus || params.community || concepts.items.find((c) => c.state === "confirmed")?.concept_id || concepts.items[0]?.concept_id || null}
              initialDepth={depth}
              initialCandidates={includeCandidates}
              initialCommunity={params.community || null}
            />
          </div>
        ) : (
          <div>
            <h2 className="mb-2 text-lg font-semibold">Concepts</h2>
            <form className="mb-3 flex flex-wrap gap-2">
              <input type="hidden" name="tab" value="concepts" />
              <Input name="search" aria-label="Search concepts" data-page-search placeholder="Search concepts" defaultValue={params.search || ""} className="min-w-0 flex-1 basis-48 sm:max-w-xs" />
              <Button variant="secondary">Search</Button>
            </form>
            {concepts.items.length ? (
              <div className="overflow-x-auto">
                <div className="min-w-[28rem]">
                  {concepts.items.map((concept) => <ConceptRow key={concept.concept_id} concept={concept} />)}
                </div>
              </div>
            ) : <p className="text-sm text-muted-foreground">No concepts.</p>}
          </div>
        )}
      </div>
    </ConceptPanelProvider>
  );
}
