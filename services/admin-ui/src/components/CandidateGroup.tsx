"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";

/** One source document's candidates under a heading with the whole group's count and "Select all". */
export function CandidateGroup({
  documentId,
  title,
  count,
  continued = false,
  rowCount,
  selectedCount,
  onSelectAll,
  children,
}: {
  documentId: string;
  title?: string | null;
  /** Candidates in the whole group, across pages. */
  count: number;
  /** The group started on an earlier page. */
  continued?: boolean;
  /** Its rows on this page, which "Select all" selects. */
  rowCount: number;
  selectedCount: number;
  /** Omit for a reader, who can't review. */
  onSelectAll?: (selected: boolean) => void;
  children: ReactNode;
}) {
  const headingId = useId();
  const checkbox = useRef<HTMLInputElement>(null);
  const name = title || "Untitled document";
  const all = rowCount > 0 && selectedCount === rowCount;
  useEffect(() => {
    if (checkbox.current) checkbox.current.indeterminate = selectedCount > 0 && !all;
  }, [selectedCount, all]);
  return (
    <section aria-labelledby={headingId} className="space-y-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b pb-1.5">
        <h3 id={headingId} className="min-w-0 flex-1 break-words text-sm font-semibold">
          <a href={`/entities/${documentId}`} className="text-fg underline-offset-4 hover:underline">
            {name}
          </a>
          {continued ? <span className="font-normal text-fg-muted"> (continued)</span> : null}
        </h3>
        <span className="text-xs text-fg-muted">
          {count} {count === 1 ? "candidate" : "candidates"}
        </span>
        {onSelectAll ? (
          <label className="inline-flex min-h-[24px] cursor-pointer items-center gap-1.5 text-xs">
            <input
              ref={checkbox}
              type="checkbox"
              checked={all}
              onChange={(event) => onSelectAll(event.target.checked)}
              aria-label={`Select all candidates from ${name}`}
              className="h-4 w-4 accent-brand"
            />
            Select all
          </label>
        ) : null}
      </div>
      <ul className="divide-y">{children}</ul>
    </section>
  );
}
