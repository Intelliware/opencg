"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { ConceptPanel } from "@/components/ConceptPanel";
import { useConceptPanel } from "@/lib/concept-panel";

/** The graph page's concept panel, and the rewrite of the old `concept_id` detail links. */
export function GraphConceptPanel({
  tab,
  canWrite,
  onShowCommunity,
}: {
  tab: string;
  canWrite: boolean;
  /** The Map is mounted: switch it to this concept's community view. */
  onShowCommunity: (conceptId: string) => void;
}) {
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
          onShowCommunity(id);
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
