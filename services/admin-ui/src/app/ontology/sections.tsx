import type { ConceptLink, LineageTargetKind } from "@opencg/shared";

import { ConceptLinkRow } from "@/components/ConceptLinkRow";
import { LineageTrail } from "@/components/LineageTrail";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { Skeleton } from "@/components/ui/skeleton";
import { getConceptLinks, getEntity, getLineage } from "@/lib/api";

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

/** A concept's links grouped by link type, each target resolved to its document. */
export async function LinksSection({ id }: { id: string }) {
  const read = await getConceptLinks(id);
  if (read.status === "policy_unavailable") return <PolicyUnavailable />;
  const links = read.status === "ok" ? read.data.items : [];
  if (!links.length) return <p className="text-sm text-fg-muted">No links to show</p>;
  const entities = new Map(
    await Promise.all(
      [...new Set(links.map((l) => l.entity_id).filter((e): e is string => Boolean(e)))].map(
        async (entityId) => [entityId, await getEntity(entityId)] as const,
      ),
    ),
  );
  const byType = new Map<string, ConceptLink[]>();
  for (const link of links) byType.set(link.link_type, [...(byType.get(link.link_type) ?? []), link]);
  return (
    <div className="space-y-3">
      {[...byType.entries()].map(([type, group]) => (
        <div key={type}>
          <h3 className="mb-1 text-sm font-medium">{type}</h3>
          <ul className="divide-y rounded-md border">
            {group.map((link) => {
              const entity = link.entity_id ? entities.get(link.entity_id) : null;
              return (
                <li key={link.link_id}>
                  <ConceptLinkRow link={link} target={entity ? { title: entity.title, source_uri: entity.source_uri } : undefined} />
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}
