"use client";

import { useState } from "react";
import type { EvidenceRef } from "@opencg/shared";
import { cn } from "@/lib/utils";

/** Links shown before the rest collapse behind "+N more". */
const VISIBLE_LINKS = 3;
/** A quotation longer than this starts clamped to three lines. */
const LONG_SPAN = 180;

/** The link label: the document's title, the entity's, the URI's last segment, or a placeholder. */
export function evidenceLabel(ref: EvidenceRef): string {
  const segment = ref.source_uri?.split(/[/#]/).filter(Boolean).pop();
  return ref.document_title || ref.title || segment || "Untitled source";
}

function SourceLink({ source }: { source: EvidenceRef }) {
  return (
    <a
      href={`/entities/${source.document_id}`}
      title={source.source_uri ?? undefined}
      className="inline-flex min-h-[24px] items-center font-medium text-primary underline-offset-4 hover:underline"
    >
      {evidenceLabel(source)}
    </a>
  );
}

/**
 * The evidence behind a relationship: the strongest source with its heading and
 * the passage the extractor quoted, then links to the others.
 */
export function EvidenceQuote({
  evidence,
  className,
}: {
  evidence: readonly EvidenceRef[];
  className?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const [showAll, setShowAll] = useState(false);
  if (!evidence.length) return null;

  const [first, ...rest] = evidence;
  const long = (first.span?.length ?? 0) > LONG_SPAN;
  const visible = showAll ? rest : rest.slice(0, VISIBLE_LINKS - 1);
  const hidden = rest.length - visible.length;

  return (
    <div className={cn("space-y-1 text-xs", className)}>
      <p className="text-fg-muted">
        <SourceLink source={first} />
        {first.heading_path ? <span> · {first.heading_path.split(" > ").join(" › ")}</span> : null}
      </p>
      {first.span ? (
        <figure className="border-l-2 pl-2">
          <blockquote className={cn("italic text-fg", long && !expanded && "line-clamp-3")}>
            <a
              href={`/entities/${first.entity_id}`}
              title="Open the quoted passage"
              className="block text-inherit no-underline hover:underline"
            >
              “{first.span}”
            </a>
          </blockquote>
          {long ? (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="min-h-[24px] text-primary underline-offset-4 hover:underline"
            >
              {expanded ? "Show less" : "Show more"}
            </button>
          ) : null}
        </figure>
      ) : null}
      {visible.length || hidden ? (
        <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-fg-muted">
          <span>Also in</span>
          {visible.map((source) => (
            <SourceLink key={source.entity_id} source={source} />
          ))}
          {hidden > 0 ? (
            <button
              type="button"
              onClick={() => setShowAll(true)}
              className="min-h-[24px] text-primary underline-offset-4 hover:underline"
            >
              +{hidden} more
            </button>
          ) : null}
        </p>
      ) : null}
    </div>
  );
}
