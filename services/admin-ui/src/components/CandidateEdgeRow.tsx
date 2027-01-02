"use client";

import type { EdgeListItem } from "@opencg/shared";
import { MoreHorizontal } from "lucide-react";
import Link from "next/link";
import { useId, type Ref } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { relationshipPhrase } from "@/lib/relationship-phrases";
import { cn } from "@/lib/utils";
import { ConfidenceBar } from "./ConfidenceBar";
import { EvidenceQuote } from "./EvidenceQuote";
import { RelationshipTypeBadge } from "./RelationshipTypeBadge";

/** "Ledger depends on Catalogue". */
export function candidateSentence(edge: Pick<EdgeListItem, "type" | "from_concept_name" | "to_concept_name">): string {
  return `${edge.from_concept_name} ${relationshipPhrase(edge.type)} ${edge.to_concept_name}`;
}

export interface CandidateEdgeRowProps {
  edge: EdgeListItem;
  /** The relationship type's vocabulary description. */
  typeDescription?: string | null;
  showConfidence?: boolean;
  /** The row the keyboard is on: the one row in the tab order. */
  current?: boolean;
  selected?: boolean;
  /** Why the last write on this row failed. */
  error?: string | null;
  busy?: boolean;
  /** The review actions; omit them for a reader. */
  onToggle?: (range: boolean) => void;
  onPromote?: () => void;
  onReject?: () => void;
  onEditType?: () => void;
  onOpenConcept?: (conceptId: string, trigger: HTMLElement) => void;
  onFocusRow?: () => void;
  rowRef?: Ref<HTMLElement>;
}

/** A candidate relationship read as a sentence, with its evidence and review actions. */
export function CandidateEdgeRow({
  edge,
  typeDescription,
  showConfidence = true,
  current = false,
  selected = false,
  error,
  busy = false,
  onToggle,
  onPromote,
  onReject,
  onEditType,
  onOpenConcept,
  onFocusRow,
  rowRef,
}: CandidateEdgeRowProps) {
  const sentenceId = useId();
  const errorId = useId();
  const sentence = candidateSentence(edge);

  const name = (conceptId: string, label: string) =>
    onOpenConcept ? (
      <button
        type="button"
        onClick={(event) => onOpenConcept(conceptId, event.currentTarget)}
        className="font-semibold text-fg underline decoration-border-strong underline-offset-4 hover:decoration-fg"
      >
        {label}
      </button>
    ) : (
      <strong>{label}</strong>
    );

  const descriptions = [
    [edge.from_concept_name, edge.from_concept_description],
    [edge.to_concept_name, edge.to_concept_description],
  ].filter((entry): entry is [string, string] => Boolean(entry[1]));

  async function copyIds() {
    try {
      await navigator.clipboard.writeText(`edge ${edge.edge_id}\nfrom ${edge.from_concept_id}\nto ${edge.to_concept_id}`);
      toast.success("IDs copied");
    } catch {
      toast.error("Couldn't copy the IDs.");
    }
  }

  return (
    <li>
      <article
        ref={rowRef}
        tabIndex={current ? 0 : -1}
        aria-labelledby={sentenceId}
        aria-describedby={error ? errorId : undefined}
        onFocus={onFocusRow}
        className={cn(
          "flex flex-col gap-2 rounded-md px-1 py-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:flex-row md:items-start",
          selected && "bg-accent/40",
        )}
      >
        <div className="flex min-w-0 flex-1 gap-3">
          {onToggle ? (
            <input
              type="checkbox"
              checked={selected}
              onChange={() => {}}
              onClick={(event) => onToggle(event.shiftKey)}
              aria-label={`Select: ${sentence}`}
              className="mt-0.5 h-4 w-4 shrink-0 accent-brand"
            />
          ) : null}
          <div className="min-w-0 flex-1 space-y-1.5">
            <p id={sentenceId} className="break-words text-sm">
              {name(edge.from_concept_id, edge.from_concept_name)} {relationshipPhrase(edge.type)}{" "}
              {name(edge.to_concept_id, edge.to_concept_name)}
            </p>
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-fg-muted">
              <RelationshipTypeBadge type={edge.type} />
              {typeDescription ? <span className="min-w-0 break-words">{typeDescription}</span> : null}
            </p>
            {descriptions.length ? (
              <dl className="space-y-0.5 text-xs text-fg-muted">
                {descriptions.map(([label, text]) => (
                  <div key={label} className="line-clamp-2 break-words">
                    <dt className="inline font-medium text-fg">{label}: </dt>
                    <dd className="inline">{text}</dd>
                  </div>
                ))}
              </dl>
            ) : null}
            <EvidenceQuote evidence={edge.evidence ?? []} />
            {error ? (
              <p id={errorId} className="text-xs text-danger-fg">
                {error}
              </p>
            ) : null}
          </div>
        </div>
        <div className={cn("flex flex-wrap items-center gap-1.5 md:shrink-0 md:justify-end", onToggle && "pl-7 md:pl-0")}>
          {showConfidence ? <ConfidenceBar value={edge.confidence} className="mr-1" /> : null}
          {onPromote ? (
            <Button size="sm" disabled={busy} onClick={onPromote}>
              Promote
            </Button>
          ) : null}
          {onReject ? (
            <Button size="sm" variant="outline" disabled={busy} onClick={onReject}>
              Reject
            </Button>
          ) : null}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="sm" variant="ghost" aria-label={`More actions: ${sentence}`} className="px-2">
                <MoreHorizontal className="h-4 w-4" aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {onEditType ? <DropdownMenuItem onSelect={onEditType}>Edit type</DropdownMenuItem> : null}
              <DropdownMenuItem asChild>
                <Link href={`/graph?tab=map&focus=${encodeURIComponent(edge.from_concept_id)}&candidates=1`}>Open in map</Link>
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void copyIds()}>Copy IDs</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </article>
    </li>
  );
}
