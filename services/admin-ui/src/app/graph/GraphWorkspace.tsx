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
  children,
}: {
  tab: GraphTab;
  canWrite: boolean;
  /** A concept id whose whole community the Map opens on (the shared link). */
  initialCommunity: string | null;
  explorer: ExplorerProps;
  /** The content of every tab except the Map. */
  children: ReactNode;
}) {
  const [communityOf, setCommunityOf] = useState<string | null>(initialCommunity);
  return (
    <>
      <GraphConceptPanel tab={tab} canWrite={canWrite} onShowCommunity={setCommunityOf} />
      <GraphTabs tab={tab}>
        {tab === "map" ? (
          <div>
            <h2 className="mb-2 text-lg font-semibold">Map</h2>
            <GraphExplorer {...explorer} communityOf={communityOf} onCommunityChange={setCommunityOf} />
          </div>
        ) : (
          children
        )}
      </GraphTabs>
    </>
  );
}
