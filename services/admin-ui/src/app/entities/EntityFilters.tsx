import { Button } from "@/components/ui/button";

const inputClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:opacity-60";

export interface EntityFiltersProps {
  source?: string;
  classification?: string;
  freshnessState?: string;
  sort?: string;
  limit?: number;
  /**
   * While the page loads, its loading.tsx renders the same form, disabled:
   * the same markup wraps the same way at every width, so the list below
   * starts where it will stay.
   */
  disabled?: boolean;
}

/** The entities page's filter form: a plain GET, so it works before hydration. */
export function EntityFilters({
  source,
  classification,
  freshnessState,
  sort,
  limit,
  disabled = false,
}: EntityFiltersProps) {
  return (
    <form method="get" className="mb-3 flex flex-wrap items-center gap-2 rounded-md border bg-card p-3">
      <input
        name="source"
        aria-label="Source"
        placeholder="source (e.g. git)"
        defaultValue={source ?? ""}
        disabled={disabled}
        className={inputClass}
      />
      <input
        name="classification"
        aria-label="Classification"
        placeholder="classification"
        defaultValue={classification ?? ""}
        disabled={disabled}
        className={inputClass}
      />
      <select
        name="freshness_state"
        aria-label="Freshness"
        defaultValue={freshnessState ?? ""}
        disabled={disabled}
        className={inputClass}
      >
        <option value="">freshness — any</option>
        <option value="fresh">fresh</option>
        <option value="stale">stale</option>
        <option value="unknown">unknown</option>
      </select>
      <select name="sort" aria-label="Sort" defaultValue={sort ?? ""} disabled={disabled} className={inputClass}>
        <option value="">sort — newest first</option>
        <option value="quality">Quality — highest first</option>
      </select>
      {limit === undefined ? null : <input type="hidden" name="limit" value={limit} />}
      <Button type="submit" size="sm" disabled={disabled}>
        Apply
      </Button>
    </form>
  );
}
