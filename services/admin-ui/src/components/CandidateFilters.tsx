"use client";

import type { EdgeFacetCount, EdgeFacets, EdgeSort } from "@opencg/shared";
import Link from "next/link";
import { useId } from "react";

import { cn } from "@/lib/utils";

export type CandidateFilterName = "type" | "document" | "extractor" | "sort";

export interface CandidateFilterValues {
  type?: string;
  document?: string;
  extractor?: string;
  sort: EdgeSort;
}

export const CANDIDATE_SORTS: { value: EdgeSort; label: string }[] = [
  { value: "document", label: "Document" },
  { value: "confidence", label: "Confidence" },
  { value: "newest", label: "Newest" },
  { value: "type", label: "Type" },
];

interface Option {
  value: string;
  label: string;
}

/** Each value with its count; a chosen value the counts don't include stays listed. */
function counted(items: readonly (EdgeFacetCount & { title?: string | null })[], chosen: string | undefined, untitled?: string): Option[] {
  const options = items.map((item) => ({
    value: item.value,
    label: `${untitled !== undefined ? item.title || untitled : item.value} · ${item.count}`,
  }));
  if (chosen && !items.some((item) => item.value === chosen)) {
    // A document is named by its title, and an unlisted one has none here: never show its ID.
    options.unshift({ value: chosen, label: `${untitled !== undefined ? "Chosen document" : chosen} · 0` });
  }
  return options;
}

const SELECT =
  "h-9 w-full min-w-0 rounded-md border border-input bg-background px-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

function Filter({
  label,
  value,
  all,
  options,
  onChange,
}: {
  label: string;
  value: string;
  all?: string;
  options: Option[];
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-xs font-medium text-fg-muted">
        {label}
      </label>
      <select id={id} value={value} onChange={(event) => onChange(event.target.value)} className={SELECT}>
        {all !== undefined ? <option value="">{all}</option> : null}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

/** Filters and sort for the candidate queue, with counts from the list's facets. */
export function CandidateFilters({
  facets,
  values,
  onChange,
  clearHref,
  className,
}: {
  facets?: EdgeFacets;
  values: CandidateFilterValues;
  onChange: (name: CandidateFilterName, value: string) => void;
  /** Where "Clear filters" goes; shown only while a filter is set. */
  clearHref: string;
  className?: string;
}) {
  const filtered = Boolean(values.type || values.document || values.extractor);
  return (
    <div className={cn("space-y-2", className)}>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        <Filter
          label="Relationship type"
          all="All types"
          value={values.type ?? ""}
          options={counted(facets?.types ?? [], values.type)}
          onChange={(value) => onChange("type", value)}
        />
        <Filter
          label="Source document"
          all="All documents"
          value={values.document ?? ""}
          options={counted(facets?.documents ?? [], values.document, "Untitled document")}
          onChange={(value) => onChange("document", value)}
        />
        <Filter
          label="Extractor"
          all="All extractors"
          value={values.extractor ?? ""}
          options={counted(facets?.extractors ?? [], values.extractor)}
          onChange={(value) => onChange("extractor", value)}
        />
        <Filter label="Sort by" value={values.sort} options={CANDIDATE_SORTS} onChange={(value) => onChange("sort", value)} />
      </div>
      {filtered ? (
        <Link href={clearHref} className="inline-flex min-h-[24px] items-center text-sm text-primary underline-offset-4 hover:underline">
          Clear filters
        </Link>
      ) : null}
    </div>
  );
}
