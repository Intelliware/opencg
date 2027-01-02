import type { ConceptListItem, RelationshipEdge } from "@opencg/shared";

import { listGraphConcepts, listGraphEdges } from "@/lib/api";
import { PAGE_SIZE } from "@/lib/paging";

/** Where the Map opens when the URL names no focus. */
export type MapSeed =
  | { kind: "focus"; conceptId: string; candidates: boolean }
  | { kind: "no-relationships"; concepts: readonly ConceptListItem[] }
  | { kind: "empty" };

export const CANDIDATE_SEED_NOTE = "No confirmed relationships yet, so the map shows candidates.";

/** The concept at the end of the most edges; a tie goes to the one seen first. */
export function busiestConcept(edges: readonly Pick<RelationshipEdge, "from_concept_id" | "to_concept_id">[]): string | null {
  const counts = new Map<string, number>();
  for (const edge of edges) {
    for (const id of [edge.from_concept_id, edge.to_concept_id]) counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  let best: string | null = null;
  let most = 0;
  for (const [id, count] of counts) {
    if (count > most) [best, most] = [id, count];
  }
  return best;
}

/**
 * The busiest concept in the first page of confirmed relationships, then of
 * candidates (with candidates shown), so the seed always has a relationship
 * on the map. With no relationships, the first concepts to start from.
 */
export async function pickMapSeed(): Promise<MapSeed> {
  for (const state of ["confirmed", "candidate"] as const) {
    const { items } = await listGraphEdges({ state, limit: PAGE_SIZE });
    const conceptId = busiestConcept(items);
    if (conceptId) return { kind: "focus", conceptId, candidates: state === "candidate" };
  }
  const { items } = await listGraphConcepts({ state: "confirmed,candidate", limit: 10 });
  return items.length ? { kind: "no-relationships", concepts: items } : { kind: "empty" };
}
