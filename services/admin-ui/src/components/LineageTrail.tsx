"use client";

import type { LineageActivity, LineageInput, LineageRow } from "@opencg/shared";
import Link from "next/link";
import { useState } from "react";

import { groupLineage, type LineageItem } from "@/lib/ontology";
import { cn } from "@/lib/utils";

export const LINEAGE_PAGE_SIZE = 20;
const INDUCTION_INPUTS_SHOWN = 3;

const ACTIVITY: Record<LineageActivity, string> = {
  extraction: "Extracted from",
  code_extraction: "Code extraction",
  kind_induction: "Kinds induced from a sample",
  classification: "Kind assigned",
  name_match: "Matched by name",
  merge: "Merged",
  edit: "Edited",
  backfill: "Recorded at migration",
  import: "Imported",
};

export const BACKFILL_NOTE =
  "Recorded when lineage was added. The revision shown may be later than the one this was extracted from.";

function text(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

function Time({ at }: { at: string }) {
  // Formatted the same on the server and the client: no locale, no timezone.
  return <time dateTime={at}>{at.slice(0, 10)}</time>;
}

function Document({ input }: { input: LineageInput }) {
  const id = input.parent_entity_id ?? input.entity_id;
  const title = input.title ?? input.source_uri ?? "Untitled document";
  const meta = [input.source_uri && input.source_uri !== title ? input.source_uri : null, input.source_revision ? `@ ${input.source_revision.slice(0, 7)}` : null, input.classification]
    .filter(Boolean)
    .join(" · ");
  return (
    <span className="min-w-0 break-all">
      {id ? <Link href={`/entities/${encodeURIComponent(id)}`}>{title}</Link> : title}
      {meta ? <span className="text-fg-muted"> {meta}</span> : null}
    </span>
  );
}

function documents(row: LineageRow): LineageInput[] {
  return row.inputs.filter((i) => i.entity_id);
}

function RowBody({ row, mentions }: { row: LineageRow; mentions?: number }) {
  const docs = documents(row);
  const model = text(row.detail.model);
  const prompt = text(row.detail.prompt_version);
  const shown = row.activity === "kind_induction" ? docs.slice(0, INDUCTION_INPUTS_SHOWN) : docs.slice(0, 1);
  const rest = row.activity === "kind_induction" ? docs.slice(INDUCTION_INPUTS_SHOWN) : [];
  return (
    <>
      <p className="break-words">
        <strong className="font-medium">{ACTIVITY[row.activity] ?? row.activity}</strong>
        {row.activity === "edit" || row.activity === "merge" ? <> by {row.agent}</> : null}
        {shown.length ? <> </> : null}
        {shown.map((input, i) => (
          <span key={`${input.entity_id}-${i}`}>
            {i > 0 ? ", " : ""}
            <Document input={input} />
          </span>
        ))}
        {mentions ? <span className="text-fg-muted"> · {mentions} mentions</span> : null}
        <span className="text-fg-muted"> · <Time at={row.at} /></span>
      </p>
      {rest.length ? (
        <details className="text-sm">
          <summary className="cursor-pointer text-fg-muted">{rest.length} more documents</summary>
          <ul className="ml-4 list-disc">
            {rest.map((input, i) => (
              <li key={`${input.entity_id}-${i}`}>
                <Document input={input} />
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {model || (row.activity !== "edit" && row.activity !== "merge" && row.agent) ? (
        <p className="break-words text-xs text-fg-muted">
          {model ? `model ${model}${prompt ? ` · prompt ${prompt}` : ""}` : `by ${row.agent}`}
        </p>
      ) : null}
      {row.backfilled ? <p className="text-xs text-fg-muted">{BACKFILL_NOTE}</p> : null}
    </>
  );
}

function Items({ items, noun }: { items: readonly LineageItem[]; noun: string }) {
  return (
    <ol className="space-y-3">
      {items.map((item, i) => {
        if (item.type === "row") {
          return (
            <li key={item.row.provenance_id} className="space-y-0.5">
              <RowBody row={item.row} />
            </li>
          );
        }
        if (item.type === "fold") {
          return (
            <li key={`fold-${item.rows[0].provenance_id}`} className="space-y-0.5">
              <RowBody row={item.rows[0]} mentions={item.rows.length} />
              <details className="text-sm">
                <summary className="cursor-pointer text-fg-muted">Show the {item.rows.length} mentions</summary>
                <ol className="ml-4 list-decimal space-y-1">
                  {item.rows.map((row) => (
                    <li key={row.provenance_id}>
                      <Time at={row.at} />
                      {row.inputs.find((n) => n.entity_id)?.entity_id ? (
                        <span className="text-fg-muted"> · {row.inputs.find((n) => n.entity_id)?.entity_id}</span>
                      ) : null}
                    </li>
                  ))}
                </ol>
              </details>
            </li>
          );
        }
        return (
          <li key={`merge-${item.row.provenance_id}-${i}`} className="space-y-1">
            <RowBody row={item.row} />
            {item.nested.length ? (
              <div className="ml-4 border-l pl-3">
                <p className="text-xs font-medium text-fg-muted">Before the merge: {text(item.row.detail.absorbed_name) ?? `Merged ${noun}`}</p>
                <Items items={item.nested} noun={noun} />
              </div>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}

export interface LineageTrailProps {
  /** The rows the API returned, newest first. The trail shows these and nothing else. */
  rows: readonly LineageRow[];
  className?: string;
}

/** The lineage list, grouped and foldable. "Show all" reveals rows already loaded; it makes no request. */
export function LineageTrail({ rows, className }: LineageTrailProps) {
  const [all, setAll] = useState(false);
  const items = groupLineage(rows);
  if (!items.length) return <p className={cn("text-sm text-fg-muted", className)}>No lineage to show</p>;
  const noun = rows[0]?.target_kind === "kind" ? "kind" : "concept";
  const visible = all ? items : items.slice(0, LINEAGE_PAGE_SIZE);
  return (
    <div className={cn("space-y-3 text-sm", className)}>
      <Items items={visible} noun={noun} />
      {!all && items.length > LINEAGE_PAGE_SIZE ? (
        <button type="button" onClick={() => setAll(true)} className="rounded border px-3 py-1 text-sm hover:bg-accent">
          Show all
        </button>
      ) : null}
    </div>
  );
}
