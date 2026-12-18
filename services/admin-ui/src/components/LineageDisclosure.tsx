"use client";

import type { LineageRow } from "@opencg/shared";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useId, useRef, useState } from "react";

import { LineageTrail } from "@/components/LineageTrail";
import { cn } from "@/lib/utils";

export interface LineageDisclosureProps {
  /** Called once, the first time the disclosure opens. */
  load: () => Promise<readonly LineageRow[]>;
  /** Names the button for a screen reader, for example "Where the alias e-Transfer came from". */
  label?: string;
  className?: string;
}

type State = { state: "idle" } | { state: "loading" } | { state: "ready"; rows: readonly LineageRow[] } | { state: "error" };

/** "Where this came from": the lineage of one label, loaded the first time it opens. */
export function LineageDisclosure({ load, label, className }: LineageDisclosureProps) {
  const [open, setOpen] = useState(false);
  const [lineage, setLineage] = useState<State>({ state: "idle" });
  const requested = useRef(false);
  const panelId = useId();

  function toggle() {
    const next = !open;
    setOpen(next);
    if (next && !requested.current) {
      requested.current = true;
      setLineage({ state: "loading" });
      load().then(
        (rows) => setLineage({ state: "ready", rows }),
        () => setLineage({ state: "error" }),
      );
    }
  }

  return (
    <div className={cn("text-sm", className)}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={label}
        onClick={toggle}
        className="inline-flex min-h-6 items-center gap-1 rounded-md px-1 text-xs font-medium text-fg-muted hover:bg-accent focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring [&_svg]:size-3.5"
      >
        {open ? <ChevronDown aria-hidden="true" /> : <ChevronRight aria-hidden="true" />}
        Where this came from
      </button>
      {open ? (
        <div id={panelId} className="pl-2 pt-1">
          {lineage.state === "loading" ? <div aria-label="Loading lineage" className="h-8 animate-pulse rounded bg-muted" /> : null}
          {lineage.state === "error" ? <p className="text-danger-fg">Lineage could not be loaded.</p> : null}
          {lineage.state === "ready" && lineage.rows.length === 0 ? <p className="text-fg-muted">No lineage to show</p> : null}
          {lineage.state === "ready" && lineage.rows.length > 0 ? <LineageTrail rows={lineage.rows} /> : null}
        </div>
      ) : null}
    </div>
  );
}
