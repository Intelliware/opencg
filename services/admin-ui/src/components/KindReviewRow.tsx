"use client";

import type { ConceptKind } from "@opencg/shared";
import { MoreHorizontal } from "lucide-react";
import Link from "next/link";
import { ConceptNameLink } from "@/components/ConceptNameLink";
import { CandidateAliasRow } from "@/components/CandidateAliasRow";
import { KindBadge } from "@/components/KindBadge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { originLabel } from "@/lib/ontology";

export interface KindReviewRowProps {
  kind: ConceptKind;
  examples?: readonly { concept_id: string; name: string }[];
  busy?: boolean;
  onConfirm?: (kindId: string) => void;
  onReject?: (kindId: string) => void;
  onRename?: (kindId: string) => void;
  onEditDefinition?: (kindId: string) => void;
  onChangeParent?: (kindId: string) => void;
  onMerge?: (kindId: string) => void;
  onPromoteAlias?: (labelId: string) => void;
  onRejectAlias?: (labelId: string) => void;
}

/** A kind in review: its name, definition, origin, example concepts and candidate aliases. */
export function KindReviewRow({
  kind,
  examples = [],
  busy = false,
  onConfirm,
  onReject,
  onRename,
  onEditDefinition,
  onChangeParent,
  onMerge,
  onPromoteAlias,
  onRejectAlias,
}: KindReviewRowProps) {
  const candidate = kind.state === "candidate";
  const id = kind.kind_id;
  const menu = [
    onRename && { label: "Rename…", run: () => onRename(id) },
    onEditDefinition && { label: "Edit definition…", run: () => onEditDefinition(id) },
    onChangeParent && { label: "Change parent…", run: () => onChangeParent(id) },
    onMerge && { label: "Merge into…", run: () => onMerge(id) },
  ].filter((item): item is { label: string; run: () => void } => Boolean(item));
  const aliases = Array.isArray(kind.candidate_aliases) ? kind.candidate_aliases : null;

  return (
    <article aria-label={kind.name} className="flex flex-col gap-2 border-b px-2 py-3 text-sm">
      <div className="flex flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          <Link href={`/ontology/kinds/${id}`} className="hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            <KindBadge kind={kind} showState="always" />
          </Link>
          <p className="text-xs text-fg-muted">{originLabel(kind.origin)}</p>
        </div>
        <div className="flex items-center gap-2">
          {candidate && onConfirm ? (
            <Button size="sm" className="min-h-6 min-w-6" disabled={busy} aria-label={`Confirm kind ${kind.name}`} onClick={() => onConfirm(id)}>
              Confirm
            </Button>
          ) : null}
          {candidate && onReject ? (
            <Button variant="outline" size="sm" className="min-h-6 min-w-6" disabled={busy} aria-label={`Reject kind ${kind.name}`} onClick={() => onReject(id)}>
              Reject
            </Button>
          ) : null}
          {menu.length ? (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="icon" className="h-8 w-8" disabled={busy} aria-label={`More actions for ${kind.name}`}>
                  <MoreHorizontal aria-hidden />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {menu.map((item) => (
                  <DropdownMenuItem key={item.label} onSelect={item.run}>
                    {item.label}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          ) : null}
        </div>
      </div>
      {kind.definition ? <p className="break-words">{kind.definition}</p> : <p className="text-fg-muted">No definition to show</p>}
      <div>
        <h4 className="text-xs font-medium text-fg-muted">Example concepts</h4>
        {examples.length ? (
          <ul className="flex flex-wrap gap-x-3 gap-y-1">
            {examples.slice(0, 3).map((e) => (
              <li key={e.concept_id}>
                <ConceptNameLink conceptId={e.concept_id} className="underline-offset-2 hover:underline">
                  {e.name}
                </ConceptNameLink>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-fg-muted">No concepts to show</p>
        )}
      </div>
      {aliases ? (
        <section aria-label={`Candidate aliases for ${kind.name}`}>
          <h4 className="text-xs font-medium text-fg-muted">Candidate aliases</h4>
          {aliases.length ? (
            aliases.map((alias) => (
              <CandidateAliasRow
                key={alias.label_id}
                alias={alias}
                busy={busy}
                onPromote={onPromoteAlias ? (labelId) => onPromoteAlias(labelId) : undefined}
                onReject={onRejectAlias ? (labelId) => onRejectAlias(labelId) : undefined}
              />
            ))
          ) : (
            <p className="text-fg-muted">No candidate aliases to show</p>
          )}
        </section>
      ) : null}
    </article>
  );
}
