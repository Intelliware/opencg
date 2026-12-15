"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { ConceptPanel } from "@/components/ConceptPanel";
import { useConceptPanel } from "@/lib/concept-panel";

/** Dispatched on `window` with a concept id: the Map shows that concept's community. */
export const SHOW_COMMUNITY_EVENT = "opencg:show-community";

/** The graph page's concept panel, and the rewrite of the old `concept_id` detail links. */
export function GraphConceptPanel({ tab, canWrite }: { tab: string; canWrite: boolean }) {
  const router = useRouter();
  const panel = useConceptPanel();

  useEffect(() => {
    const qs = new URLSearchParams(window.location.search);
    const legacy = qs.get("concept_id");
    if (!legacy) return;
    qs.delete("concept_id");
    qs.set("tab", "concepts");
    qs.set("concept", legacy);
    window.history.replaceState(null, "", `${window.location.pathname}?${qs}`);
  }, []);

  return (
    <ConceptPanel
      canWrite={canWrite}
      onShowCommunity={(id) => {
        if (tab === "map") {
          // The map is mounted: tell it, and it switches to the community view.
          window.dispatchEvent(new CustomEvent(SHOW_COMMUNITY_EVENT, { detail: id }));
        } else {
          panel.detachHistory();
          router.push(`/graph?tab=map&focus=${encodeURIComponent(id)}&community=${encodeURIComponent(id)}&concept=${encodeURIComponent(id)}`);
        }
      }}
      onOpenInMap={
        tab === "map"
          ? undefined
          : (id) => {
              panel.detachHistory();
              router.push(`/graph?tab=map&focus=${encodeURIComponent(id)}&concept=${encodeURIComponent(id)}`);
            }
      }
    />
  );
}
