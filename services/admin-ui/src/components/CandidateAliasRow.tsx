"use client";

import type { CandidateAlias } from "@opencg/shared";
import { useId } from "react";
import { Button } from "@/components/ui/button";

export interface CandidateAliasRowProps {
  alias: CandidateAlias;
  /** Without the callbacks (a read-only caller or page) the alias shows as text alone. */
  onPromote?: (labelId: string) => void;
  onReject?: (labelId: string) => void;
  busy?: boolean;
}

/** One proposed alias with Promote and Reject. Writes are the caller's callbacks. */
export function CandidateAliasRow({ alias, onPromote, onReject, busy = false }: CandidateAliasRowProps) {
  const hintId = useId();
  const hint = "Induction won't propose this alias for this kind again.";
  return (
    <div className="flex flex-wrap items-center gap-2 py-1 text-sm">
      <span className="min-w-0 flex-1 break-words">{alias.value}</span>
      {onPromote ? (
      <Button
        variant="outline"
        size="sm"
        className="min-h-6 min-w-6"
        disabled={busy}
        aria-label={`Promote alias ${alias.value}`}
        onClick={() => onPromote(alias.label_id)}
      >
        Promote
      </Button>
      ) : null}
      {onReject ? (
      <Button
        variant="outline"
        size="sm"
        className="min-h-6 min-w-6"
        disabled={busy}
        aria-label={`Reject alias ${alias.value}`}
        aria-describedby={hintId}
        title={hint}
        onClick={() => onReject(alias.label_id)}
      >
        Reject
      </Button>
      ) : null}
      {onReject ? (
        <span id={hintId} className="sr-only">
          {hint}
        </span>
      ) : null}
    </div>
  );
}
