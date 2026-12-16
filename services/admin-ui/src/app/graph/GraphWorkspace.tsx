"use client";

import { useState, type ComponentProps, type ReactNode } from "react";
import { GraphTabs, type GraphTab } from "@/components/GraphTabs";
import { GraphConceptPanel } from "./GraphConceptPanel";
import { GraphExplorer } from "./GraphExplorer";

type ExplorerProps = Omit<ComponentProps<typeof GraphExplorer>, "communityOf" | "onCommunityChange">;

/**
 * Owns the Map's view mode (a neighbourhood, or one concept's whole community)
 * so the concept panel's "Show community" and the Map share it through props.
 */
export function GraphWorkspace({
  tab,
  canWrite,
  initialCommunity,
  explorer,
  mapNote = null,
  mapStart = null,
  children,
}: {
  tab: GraphTab;
  canWrite: boolean;
  /** A concept id whose whole community the Map opens on (the shared link). */
  initialCommunity: string | null;
  explorer: ExplorerProps;
  /** Why the Map opened the way it did, shown above it. */
  mapNote?: string | null;
  /** Shown instead of the Map when there is nothing to draw yet. */
  mapStart?: ReactNode;
  /** The content of every tab except the Map. */
  children: ReactNode;
}) {
  const [communityOf, setCommunityOf] = useState<string | null>(initialCommunity);
  return (
    <>
      <GraphConceptPanel tab={tab} canWrite={canWrite} onShowCommunity={setCommunityOf} />
      <GraphTabs tab={tab}>
        {tab === "map" ? (
          <div className="space-y-2">
            <h2 className="text-lg font-semibold">Map</h2>
            {mapNote ? <p className="text-sm text-fg-muted">{mapNote}</p> : null}
            {mapStart ?? <GraphExplorer {...explorer} communityOf={communityOf} onCommunityChange={setCommunityOf} />}
          </div>
        ) : (
          children
        )}
      </GraphTabs>
    </>
  );
}
