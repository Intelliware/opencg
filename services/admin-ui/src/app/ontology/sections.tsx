import type { LineageTargetKind } from "@opencg/shared";

import type { ShortlistEntity } from "@/components/EntityTargetPicker";
import { LineageTrail } from "@/components/LineageTrail";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { Skeleton } from "@/components/ui/skeleton";
import { getConceptLinks, getEntity, getLineage, listLinkVocab } from "@/lib/api";
import { ConceptLinks } from "./LinkActions";

// Server components that read their own data, so a page can put the slow one
// (lineage) in a Suspense of its own and keep the rest of the page still.

export function LineageSkeleton() {
  return (
    <div aria-busy="true" className="space-y-2">
      <span className="sr-only">Loading lineage…</span>
      {Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-8 w-full" />)}
    </div>
  );
}

/** The lineage rows the API returned for a target, and nothing about any it withheld. */
export async function LineageSection({ targetKind, id }: { targetKind: LineageTargetKind; id: string }) {
  const read = await getLineage(targetKind, id);
  if (read.status === "policy_unavailable") return <PolicyUnavailable />;
  return <LineageTrail rows={read.status === "ok" ? read.data.items : []} />;
}

/** A concept's links, each target resolved to its document, with the editing actions. */
export async function LinksSection({ id }: { id: string }) {
  const [read, vocab, lineage] = await Promise.all([getConceptLinks(id), listLinkVocab(), getLineage("concept", id)]);
  if (read.status === "policy_unavailable") return <PolicyUnavailable />;
  const links = read.status === "ok" ? read.data.items : [];
  const entityIds = [...new Set(links.map((l) => l.entity_id).filter((e): e is string => Boolean(e)))];
  const resolved = await Promise.all(entityIds.map(async (entityId) => [entityId, await getEntity(entityId)] as const));
  const targets: Record<string, { title?: string | null; source_uri?: string | null }> = {};
  for (const [entityId, entity] of resolved) if (entity) targets[entityId] = { title: entity.title, source_uri: entity.source_uri };
  // The documents this concept came from: entitled to this caller by construction.
  const shortlist = new Map<string, ShortlistEntity>();
  for (const row of lineage.status === "ok" ? lineage.data.items : []) {
    for (const input of row.inputs) {
      if (input.entity_id && !shortlist.has(input.entity_id)) {
        shortlist.set(input.entity_id, { entity_id: input.entity_id, title: input.title, source_uri: input.source_uri });
      }
    }
  }
  return (
    <ConceptLinks
      conceptId={id}
      links={links}
      targets={targets}
      linkTypes={vocab.status === "ok" ? vocab.data.items : []}
      shortlist={[...shortlist.values()]}
    />
  );
}
