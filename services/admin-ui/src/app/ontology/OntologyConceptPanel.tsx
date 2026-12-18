"use client";

import type { ConceptKind } from "@opencg/shared";
import { useRouter } from "next/navigation";

import { ConceptPanel } from "@/components/ConceptPanel";
import { useConceptPanel } from "@/lib/concept-panel";

/**
 * The shared concept panel on the ontology screens, showing each concept's
 * kind and trail. Its "Open in map" goes to the map; "Open full page" is the
 * panel's own link to the concept page.
 */
export function OntologyConceptPanel({ canWrite, kinds }: { canWrite: boolean; kinds: readonly ConceptKind[] }) {
  const router = useRouter();
  const panel = useConceptPanel();
  return (
    <ConceptPanel
      canWrite={canWrite}
      kinds={kinds}
      onOpenInMap={(id) => {
        panel.detachHistory();
        router.push(`/graph?tab=map&focus=${encodeURIComponent(id)}&concept=${encodeURIComponent(id)}`);
      }}
    />
  );
}
