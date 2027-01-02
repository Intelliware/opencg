import Link from "next/link";
import type { VectorSearchHit } from "@opencg/shared";
import { Badge } from "@/components/ui/badge";
import { vectorSearchHref } from "@/lib/search";
import { cn } from "@/lib/utils";
import { VectorHit } from "./VectorHit";

export interface RankedHit {
  hit: VectorSearchHit;
  /** 1-based position in the search's hit list. */
  rank: number;
}

export interface VectorHitGroup {
  /** The document: the passages' `parent_entity_id`, or a whole-document hit's own ID. */
  documentId: string;
  /** Best first. */
  hits: RankedHit[];
}

/** Hits grouped by document, each group at its best hit's rank and its passages in rank order. */
export function groupHitsByDocument(hits: readonly VectorSearchHit[]): VectorHitGroup[] {
  const groups = new Map<string, VectorHitGroup>();
  hits.forEach((hit, index) => {
    const documentId = hit.parent_entity_id || hit.entity_id;
    let group = groups.get(documentId);
    if (!group) {
      group = { documentId, hits: [] };
      groups.set(documentId, group);
    }
    group.hits.push({ hit, rank: index + 1 });
  });
  return [...groups.values()];
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** "10 passages from 8 documents". */
export function passageCountLine(hits: number, documents: number): string {
  return `${plural(hits, "passage", "passages")} from ${plural(documents, "document", "documents")}`;
}

/** The search for a passage's text, with the same number of results. */
export function moreLikeThisHref(hit: VectorSearchHit, topK: number): string {
  return vectorSearchHref(hit.snippet || hit.title || hit.entity_id, topK);
}

export interface VectorResultGroupProps {
  group: VectorHitGroup;
  /** The current search's `k`, kept by "More like this". */
  topK: number;
  className?: string;
}

/** One document in the vector results: its title and source, its best passage, and the rest behind a disclosure. */
export function VectorResultGroup({ group, topK, className }: VectorResultGroupProps) {
  const [best, ...more] = group.hits;
  const { hit } = best;
  const titleId = `vector-result-${best.rank}`;
  return (
    <article aria-labelledby={titleId} className={cn("min-w-0 border-b p-3 last:border-b-0", className)}>
      <header className="mb-2 min-w-0">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <h2 id={titleId} className="min-w-0 break-words text-sm font-semibold">
            <Link
              href={`/entities/${group.documentId}`}
              prefetch={false}
              className="text-primary underline-offset-4 hover:underline"
            >
              {hit.title || group.documentId}
            </Link>
          </h2>
          <span className="text-xs text-muted-foreground">{hit.source}</span>
          <Badge variant="outline" className="px-1.5 py-0 text-[11px] font-normal">
            {hit.classification}
          </Badge>
          {hit.collection ? (
            <Badge variant="secondary" className="px-1.5 py-0 text-[11px] font-normal text-muted-foreground">
              {hit.collection}
            </Badge>
          ) : null}
        </div>
        <div className="mt-0.5 break-all text-xs text-muted-foreground">{hit.source_uri}</div>
      </header>
      <VectorHit hit={hit} rank={best.rank} moreLikeThisHref={moreLikeThisHref(hit, topK)} />
      {more.length ? (
        <details className="mt-2">
          <summary className="inline-flex min-h-[24px] cursor-pointer items-center text-xs text-primary underline-offset-4 hover:underline">
            {plural(more.length, "more passage", "more passages")} from this document
          </summary>
          <div className="mt-2 space-y-3 border-l-2 pl-3">
            {more.map(({ hit: passage, rank }) => (
              <VectorHit
                key={passage.entity_id}
                hit={passage}
                rank={rank}
                moreLikeThisHref={moreLikeThisHref(passage, topK)}
              />
            ))}
          </div>
        </details>
      ) : null}
    </article>
  );
}
