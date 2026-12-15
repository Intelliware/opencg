import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { SelectionReason } from "@/components/SelectionReason";
import type { FragmentExplanation, SandboxFragment } from "@opencg/shared";

export interface SourceFragmentCardProps {
  fragment: SandboxFragment;
  /** Cited in the answer, or unused. */
  cited: boolean;
  highlighted?: boolean;
  /** The audit record of the retrieval that returned it. */
  auditId?: number | null;
  /** Why retrieval returned it, when the trace has the explanation. */
  reason?: FragmentExplanation | null;
  /** Picks the fragment so the Graph tab can highlight its concepts. */
  onSelect?: () => void;
  /** Replaces the cited/unused badge's words, for pages where "cited" is not the question. */
  usageLabels?: { used: string; unused: string };
  /** More lines under the card, such as what relies on it. */
  footer?: React.ReactNode;
}

/** One fragment the model received: where it came from and whether the answer used it. Text is plain. */
export function SourceFragmentCard({ fragment, cited, highlighted = false, auditId, reason, onSelect, usageLabels, footer }: SourceFragmentCardProps) {
  return (
    <li
      id={`fragment-${fragment.label}`}
      data-highlighted={highlighted || undefined}
      className={cn("space-y-2 rounded-md border p-3 text-sm", highlighted && "border-primary ring-2 ring-primary/40")}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline" className="font-mono">
          {fragment.label}
        </Badge>
        <span className="min-w-0 flex-1 break-words font-medium">{fragment.title || fragment.source_uri}</span>
        <Badge variant={cited ? "default" : "secondary"}>{cited ? (usageLabels?.used ?? "cited") : (usageLabels?.unused ?? "unused")}</Badge>
      </div>
      {footer}
      {reason ? <SelectionReason explanation={reason} /> : null}
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs text-fg-muted">
        <dt>Source</dt>
        <dd className="break-all">{fragment.source}</dd>
        <dt>URI</dt>
        <dd className="break-all font-mono">{fragment.source_uri}</dd>
        <dt>Classification</dt>
        <dd>
          <Badge variant="outline">{fragment.classification}</Badge>
        </dd>
        <dt>Score</dt>
        <dd>{fragment.score.toFixed(3)}</dd>
        <dt>Tokens</dt>
        <dd>{fragment.tokens}</dd>
      </dl>
      <p className="max-h-32 overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-2 text-xs">{fragment.text}</p>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {onSelect ? (
          <button
            type="button"
            aria-pressed={highlighted}
            aria-label={`Show in graph: ${fragment.label}`}
            onClick={onSelect}
            className="text-primary underline underline-offset-2"
          >
            Show in graph
          </button>
        ) : null}
        <Link className="text-primary underline underline-offset-2" href={`/entities/${encodeURIComponent(fragment.entity_id)}`}>
          Open entity
        </Link>
        {auditId != null ? (
          <Link className="text-primary underline underline-offset-2" href={`/queries/${auditId}`}>
            Open audit record
          </Link>
        ) : null}
      </div>
    </li>
  );
}
