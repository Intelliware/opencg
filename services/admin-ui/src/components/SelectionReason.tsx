import type { FragmentExplanation } from "@opencg/shared";

import { selectionSentence } from "@/lib/sandbox";

export interface SelectionReasonProps {
  explanation: FragmentExplanation;
}

const dash = (value: number | null, digits = 3) => (value === null ? "none" : value.toFixed(digits));

/** Why retrieval returned a fragment, in one sentence, with the ranks and scores behind it on demand. */
export function SelectionReason({ explanation: e }: SelectionReasonProps) {
  return (
    <div className="space-y-1 text-xs">
      <p>
        <span className="font-medium">Why it was chosen: </span>
        <span data-testid="selection-reason">{selectionSentence(e)}</span>
      </p>
      <p className="text-fg-muted">Computed by openCG</p>
      <details>
        <summary className="cursor-pointer text-primary underline underline-offset-2">Details</summary>
        <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-fg-muted">
          <dt>Meaning rank</dt>
          <dd>{e.dense_rank ?? "not found"}</dd>
          <dt>Meaning score</dt>
          <dd>{dash(e.dense_score)}</dd>
          <dt>Keyword rank</dt>
          <dd>{e.lexical_rank ?? "no match"}</dd>
          <dt>Keyword score</dt>
          <dd>{dash(e.lexical_score)}</dd>
          <dt>Fused score</dt>
          <dd>{e.fused_score.toFixed(3)}</dd>
          <dt>Final rank</dt>
          <dd>{e.final_rank}</dd>
          <dt>Rerank score</dt>
          <dd>{e.rerank_score === null ? "not reranked" : e.rerank_score.toFixed(3)}</dd>
          <dt>Tokens</dt>
          <dd>{e.tokens}</dd>
        </dl>
      </details>
    </div>
  );
}
