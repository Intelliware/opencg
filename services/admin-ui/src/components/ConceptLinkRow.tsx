"use client";

import type { ConceptLink, LineageRow } from "@opencg/shared";
import { Check, ChevronDown, ChevronRight, Pencil, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useId, useRef, useState } from "react";

import { LineageTrail } from "@/components/LineageTrail";
import { stateClass, stateLabel } from "@/lib/ontology";
import { cn } from "@/lib/utils";

export interface ConceptLinkRowProps {
  link: ConceptLink;
  /** The linked entity's details, when it was resolved. */
  target?: { title?: string | null; source_uri?: string | null };
  onPromote?: () => void;
  onReject?: () => void;
  onDemote?: () => void;
  onEdit?: () => void;
  onRemove?: () => void;
  /** Called once, the first time "Where this came from" opens. */
  loadLineage?: () => Promise<readonly LineageRow[]>;
  className?: string;
}

const BUTTON =
  "inline-flex min-h-6 min-w-6 items-center justify-center gap-1 rounded-md border border-input px-2 text-xs font-medium hover:bg-accent focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring [&_svg]:size-3.5";

type Lineage = { state: "idle" } | { state: "loading" } | { state: "ready"; rows: readonly LineageRow[] } | { state: "error" };

export function ConceptLinkRow({ link, target, onPromote, onReject, onDemote, onEdit, onRemove, loadLineage, className }: ConceptLinkRowProps) {
  const [open, setOpen] = useState(false);
  const [lineage, setLineage] = useState<Lineage>({ state: "idle" });
  const requested = useRef(false);
  const panelId = useId();
  const type = link.link_type;

  const title = target?.title ?? target?.source_uri ?? link.label ?? link.target_iri ?? link.entity_id ?? "Unknown target";
  const secondary = link.entity_id
    ? target?.title && target.source_uri
      ? target.source_uri
      : null
    : link.label && link.target_iri
      ? link.target_iri
      : null;

  function toggle() {
    const next = !open;
    setOpen(next);
    if (next && loadLineage && !requested.current) {
      requested.current = true;
      setLineage({ state: "loading" });
      loadLineage().then(
        (rows) => setLineage({ state: "ready", rows }),
        () => setLineage({ state: "error" }),
      );
    }
  }

  return (
    <div className={cn("flex flex-col gap-2 py-2", className)}>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
        <span className="font-mono text-xs text-fg-muted">{type}</span>
        <span className="min-w-0 flex-1 break-all text-sm">
          {link.entity_id ? <Link href={`/entities/${encodeURIComponent(link.entity_id)}`}>{title}</Link> : title}
          {secondary ? <span className="text-fg-muted"> {secondary}</span> : null}
        </span>
        <span className={cn("text-xs font-medium", stateClass(link.state))}>{stateLabel(link.state)}</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {link.state === "candidate" && onPromote ? (
          <button type="button" className={BUTTON} onClick={onPromote} aria-label={`Promote link ${type}`}>
            <Check aria-hidden="true" />
            Promote
          </button>
        ) : null}
        {link.state === "candidate" && onReject ? (
          <button type="button" className={BUTTON} onClick={onReject} aria-label={`Reject link ${type}`}>
            <X aria-hidden="true" />
            Reject
          </button>
        ) : null}
        {link.state === "confirmed" && onDemote ? (
          <button type="button" className={BUTTON} onClick={onDemote} aria-label={`Demote link ${type}`}>
            Demote
          </button>
        ) : null}
        {onEdit ? (
          <button type="button" className={BUTTON} onClick={onEdit} aria-label={`Edit link ${type}`}>
            <Pencil aria-hidden="true" />
            Edit
          </button>
        ) : null}
        {onRemove ? (
          <button type="button" className={BUTTON} onClick={onRemove} aria-label={`Remove link ${type}`}>
            <Trash2 aria-hidden="true" />
            Remove
          </button>
        ) : null}
        <button type="button" className={cn(BUTTON, "border-transparent")} aria-expanded={open} aria-controls={panelId} onClick={toggle}>
          {open ? <ChevronDown aria-hidden="true" /> : <ChevronRight aria-hidden="true" />}
          Where this came from
        </button>
      </div>
      {open ? (
        <div id={panelId} className="pl-2 text-sm">
          {lineage.state === "loading" ? <div aria-label="Loading lineage" className="h-8 animate-pulse rounded bg-muted" /> : null}
          {lineage.state === "error" ? <p className="text-danger-fg">Lineage could not be loaded.</p> : null}
          {lineage.state === "idle" || (lineage.state === "ready" && lineage.rows.length === 0) ? (
            <p className="text-fg-muted">No lineage to show</p>
          ) : null}
          {lineage.state === "ready" && lineage.rows.length > 0 ? <LineageTrail rows={lineage.rows} /> : null}
        </div>
      ) : null}
    </div>
  );
}
