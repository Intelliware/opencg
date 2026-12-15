"use client";

import { Check, Copy } from "lucide-react";
import type { SandboxAnswerEvent, SandboxFragment, UsageEnvelope } from "@opencg/shared";

import { CostValue } from "@/components/CostValue";
import { Button } from "@/components/ui/button";
import { summarizeCost } from "@/lib/cost";
import { answerSegments } from "@/lib/sandbox";
import { useCopy } from "@/lib/use-copy";

export interface SandboxAnswerProps {
  answer: SandboxAnswerEvent;
  fragments: readonly SandboxFragment[];
  onCite: (label: string) => void;
  model?: string | null;
  usage?: UsageEnvelope | null;
  /** The events as JSON, for "Copy trace". */
  trace: string;
}

/**
 * The answer as plain text with citation chips. Model text is a React text
 * node: markup in it shows as characters and links are never made (design D10).
 */
export function SandboxAnswer({ answer, fragments, onCite, model, usage, trace }: SandboxAnswerProps) {
  const { copied, copy } = useCopy(trace);
  const segments = answerSegments(answer, fragments);
  return (
    <div className="space-y-2">
      <p className="whitespace-pre-wrap break-words text-sm" data-testid="answer-text">
        {segments.map((s, i) =>
          s.kind === "text" ? (
            <span key={i}>{s.text}</span>
          ) : s.fragment ? (
            <button
              key={i}
              type="button"
              onClick={() => onCite(s.label)}
              className="mx-0.5 rounded border bg-muted px-1.5 font-mono text-xs text-primary hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              aria-label={`Show source ${s.label}`}
            >
              {s.label}
            </button>
          ) : (
            <span key={i} className="mx-0.5 rounded border border-dashed px-1.5 font-mono text-xs text-warning-fg" title="No fragment has this label">
              {s.label}?
            </span>
          ),
        )}
      </p>
      {answer.unknown_citations.length ? (
        <p className="text-xs text-warning-fg">Cited labels with no source: {answer.unknown_citations.join(", ")}</p>
      ) : null}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-muted">
        {model ? <span>{model}</span> : null}
        {usage ? (
          <>
            <span>
              {usage.total_tokens_in.toLocaleString()} in, {usage.total_tokens_out.toLocaleString()} out
            </span>
            <span>{(usage.total_latency_ms / 1000).toFixed(1)} s</span>
            <CostValue summary={summarizeCost(usage.estimated_cost_usd, usage.by_provider, usage.cost_complete)} compact />
          </>
        ) : null}
        <Button type="button" variant="ghost" size="sm" onClick={copy} className="ml-auto h-7 px-2">
          {copied ? <Check className="h-3.5 w-3.5" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
          Copy trace
        </Button>
      </div>
    </div>
  );
}
