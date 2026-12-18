import type { ConceptDetail, ConceptKind } from "@opencg/shared";

import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { cache, Suspense } from "react";

import { ConceptOverview } from "@/components/ConceptOverview";
import { PageHeader } from "@/components/PageHeader";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { Button } from "@/components/ui/button";
import { getGraphConcept, listGraphVocabulary, listKinds } from "@/lib/api";
import { authMode } from "@/lib/auth/config";
import { currentSession } from "@/lib/auth/request";
import { ConceptPanelProvider } from "@/lib/concept-panel";
import { kindTrail, splitNeighbours, stateLabel } from "@/lib/ontology";
import { PolicyUnavailableError } from "@/lib/policy";
import { PAGES } from "@/lib/pages";
import { ConceptActions, RelationshipSections } from "../../ConceptActions";
import { OntologyConceptPanel } from "../../OntologyConceptPanel";
import { LineageSection, LineageSkeleton, LinksSection } from "../../sections";

export const dynamic = "force-dynamic";

interface Props {
  params: Promise<{ id: string }>;
}

type Loaded = { status: "ok"; concept: ConceptDetail } | { status: "policy_unavailable" };

/** The concept, or the not-found page. Cached, so the title and the page share one read. */
const load = cache(async (id: string): Promise<Loaded> => {
  try {
    const concept = await getGraphConcept(id);
    if (!concept) notFound();
    return { status: "ok", concept };
  } catch (error) {
    if (error instanceof PolicyUnavailableError) return { status: "policy_unavailable" };
    throw error;
  }
});

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { id } = await params;
  const loaded = await load(id);
  return { title: loaded.status === "ok" ? loaded.concept.name : PAGES.ontology.title };
}

/** The relationship vocabulary's active type names, or none while the policy is unavailable. */
async function relationshipTypes(): Promise<string[]> {
  try {
    return (await listGraphVocabulary()).filter((type) => !type.deprecated_at).map((type) => type.name);
  } catch (error) {
    if (error instanceof PolicyUnavailableError) return [];
    throw error;
  }
}

export default async function ConceptPage({ params }: Props) {
  const { id } = await params;
  const loaded = await load(id);
  if (loaded.status === "policy_unavailable") {
    return (
      <>
        <PageHeader {...PAGES.ontology} breadcrumbs={[{ label: "Ontology", href: "/ontology" }, { label: "Concept" }]} />
        <PolicyUnavailable />
      </>
    );
  }
  const { concept } = loaded;
  const [kindsRead, types] = await Promise.all([listKinds(), relationshipTypes()]);
  const kinds: ConceptKind[] = kindsRead.status === "ok" ? kindsRead.data.items : [];
  // A concept whose kind is hidden reads as unkinded (design D10).
  const trail = kindTrail(kinds, concept.kind_id);
  const split = splitNeighbours(concept.concept_id, [...concept.neighbours_confirmed, ...concept.neighbours_candidate]);
  const open = authMode() === "none";
  const session = open ? null : await currentSession();
  const canWrite = open || (session?.roles.includes("admin") ?? false);
  const kind = trail[trail.length - 1];

  return (
    <ConceptPanelProvider>
      <PageHeader
        title={concept.name}
        titleText={concept.name}
        clampTitle
        description={`${kind ? kind.name : "No kind"} · ${stateLabel(concept.state)}`}
        breadcrumbs={[
          { label: "Ontology", href: "/ontology" },
          ...trail.map((k) => ({ label: k.name, href: `/ontology?kind=${encodeURIComponent(k.kind_id)}` })),
          { label: concept.name },
        ]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <ConceptActions concept={concept} kinds={kinds} />
            <Button asChild variant="outline" size="sm">
              <Link href={`/graph?tab=map&focus=${encodeURIComponent(concept.concept_id)}`}>Open in map</Link>
            </Button>
          </div>
        }
      />
      <div className="space-y-4">
        <ConceptOverview description={concept.description} aliases={concept.aliases} trail={trail} />
        <RelationshipSections
          conceptId={concept.concept_id}
          broader={split.broader}
          narrower={split.narrower}
          related={split.related}
          hasBroaderType={types.includes("broader")}
          types={types}
        />
        <section aria-labelledby="concept-links" className="rounded-lg border p-4">
          <h2 id="concept-links" className="mb-2 text-base font-semibold">
            Links
          </h2>
          <LinksSection id={concept.concept_id} />
        </section>
        {/* Last, in its own Suspense: a long trail doesn't hold up the page or move what's above it. */}
        <section aria-labelledby="concept-lineage" className="rounded-lg border p-4">
          <h2 id="concept-lineage" className="mb-2 text-base font-semibold">
            Lineage
          </h2>
          <Suspense fallback={<LineageSkeleton />}>
            <LineageSection targetKind="concept" id={concept.concept_id} />
          </Suspense>
        </section>
      </div>
      <OntologyConceptPanel canWrite={canWrite} kinds={kinds} />
    </ConceptPanelProvider>
  );
}
