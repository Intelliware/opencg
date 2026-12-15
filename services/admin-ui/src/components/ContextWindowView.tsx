import type { SandboxContextEvent } from "@opencg/shared";

import { tokensByKind } from "@/lib/sandbox";

export interface ContextWindowViewProps {
  context: SandboxContextEvent;
  /** The model's context size in tokens, when known. */
  contextSize?: number | null;
}

const KIND_STYLE: Record<string, string> = {
  system: "bg-info",
  history: "bg-muted-foreground",
  question: "bg-primary",
  assistant: "bg-success",
  tool_result: "bg-warning",
};

/** The blocks of the model's final call in order, with tokens by kind. Block text is plain. */
export function ContextWindowView({ context, contextSize }: ContextWindowViewProps) {
  const kinds = tokensByKind(context.blocks);
  const total = Math.max(1, context.total_tokens);
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <p className="text-sm">
          {context.total_tokens.toLocaleString()} tokens
          {contextSize ? ` of ${contextSize.toLocaleString()}` : ""} in call {context.turn}
        </p>
        <div className="flex h-3 overflow-hidden rounded bg-muted" role="img" aria-label={kinds.map((k) => `${k.kind} ${k.tokens}`).join(", ")}>
          {kinds.map((k) => (
            <span key={k.kind} className={KIND_STYLE[k.kind] ?? "bg-primary"} style={{ width: `${(k.tokens / total) * 100}%` }} />
          ))}
        </div>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-muted">
          {kinds.map((k) => (
            <li key={k.kind} className="flex items-center gap-1.5">
              <span className={`h-2 w-2 rounded-full ${KIND_STYLE[k.kind] ?? "bg-primary"}`} aria-hidden />
              {k.kind.replace("_", " ")}: {k.tokens.toLocaleString()}
            </li>
          ))}
        </ul>
        {context.tools_offered.length ? (
          <p className="text-xs text-fg-muted">Tools offered: {context.tools_offered.join(", ")}</p>
        ) : null}
      </div>
      <ol className="space-y-2">
        {context.blocks.map((block, i) => (
          <li key={i} className="rounded-md border text-sm">
            <details>
              <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2">
                <span className="font-medium">{block.kind.replace("_", " ")}</span>
                <span className="text-xs text-fg-muted">{block.role}</span>
                <span className="ml-auto text-xs text-fg-muted">{block.tokens} tokens</span>
              </summary>
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words border-t bg-muted p-3 text-xs">{block.text}</pre>
            </details>
          </li>
        ))}
      </ol>
    </div>
  );
}
