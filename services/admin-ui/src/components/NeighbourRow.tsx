"use client";

import type { EvidenceRef, Neighbour } from "@opencg/shared";
import { relationshipPhrase } from "@/lib/relationship-phrases";
import { EvidenceQuote } from "./EvidenceQuote";

/** Evidence from an older pipeline carries IDs only: link each as its own document. */
function evidenceOf(neighbour: Neighbour): EvidenceRef[] {
  if (neighbour.evidence) return [...neighbour.evidence];
  return neighbour.evidence_entity_ids.map((id) => ({ entity_id: id, document_id: id }));
}

/**
 * One relationship of `conceptName`, read as a sentence that names the other
 * concept ("Ledger uses General ledger"), with its evidence beneath.
 */
export function NeighbourRow({
  neighbour,
  conceptId,
  conceptName,
  onNavigate,
}: {
  neighbour: Neighbour;
  conceptId: string;
  conceptName: string;
  onNavigate: (conceptId: string) => void;
}) {
  const { edge, peer } = neighbour;
  const outgoing = edge.from_concept_id === conceptId;
  const peerButton = (
    <button
      type="button"
      onClick={() => onNavigate(peer.concept_id)}
      className="font-medium text-primary underline-offset-4 hover:underline"
    >
      {peer.name}
    </button>
  );
  return (
    <li className="space-y-1.5 py-3">
      <div className="flex items-start gap-2 text-sm">
        <p className="min-w-0 flex-1 break-words">
          {outgoing ? (
            <>
              <span>{conceptName}</span> {relationshipPhrase(edge.type)} {peerButton}
            </>
          ) : (
            <>
              {peerButton} {relationshipPhrase(edge.type)} <span>{conceptName}</span>
            </>
          )}
        </p>
        <span className="shrink-0 text-xs tabular-nums text-fg-muted" title="Confidence">
          {edge.confidence.toFixed(2)}
        </span>
      </div>
      <EvidenceQuote evidence={evidenceOf(neighbour)} />
    </li>
  );
}
