import type { SandboxEvent } from "@opencg/shared";

export interface SandboxTimelineProps {
  events: readonly SandboxEvent[];
}

function Step({ title, meta, children }: { title: string; meta?: string; children?: React.ReactNode }) {
  return (
    <li className="rounded-md border text-sm">
      <details>
        <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2">
          <span className="font-medium">{title}</span>
          {meta ? <span className="ml-auto text-xs text-fg-muted">{meta}</span> : null}
        </summary>
        <div className="space-y-2 border-t p-3">{children}</div>
      </details>
    </li>
  );
}

const Pre = ({ children }: { children: string }) => (
  <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-2 text-xs">{children}</pre>
);

/** The model's turns, tool calls and tool results in order. Everything is shown as text. */
export function SandboxTimeline({ events }: SandboxTimelineProps) {
  const steps = events.flatMap((event, i) => {
    switch (event.event) {
      case "model_turn": {
        const d = event.data;
        return [
          <Step
            key={i}
            title={`Model turn ${d.turn}${d.tool_calls.length ? `: ${d.tool_calls.length} tool call${d.tool_calls.length === 1 ? "" : "s"}` : ": answer"}`}
            meta={`${d.tokens_in} in, ${d.tokens_out} out, ${d.latency_ms} ms`}
          >
            {d.reasoning ? (
              <>
                <p className="text-xs font-medium">The model’s own account; not verified</p>
                <Pre>{d.reasoning}</Pre>
              </>
            ) : (
              <p className="text-xs text-fg-muted">This model returned no reasoning text.</p>
            )}
            {d.text ? <Pre>{d.text}</Pre> : null}
          </Step>,
        ];
      }
      case "tool_call": {
        const d = event.data;
        return [
          <Step key={i} title={`Tool call: ${d.tool}`} meta={d.call_id}>
            <Pre>{d.arguments ? JSON.stringify(d.arguments, null, 2) : (d.raw_arguments ?? "")}</Pre>
          </Step>,
        ];
      }
      case "tool_result": {
        const d = event.data;
        return [
          <Step
            key={i}
            title={d.outcome === "ok" ? `Tool result: ${d.tool}` : `Tool error: ${d.tool}${d.error_code ? ` (${d.error_code})` : ""}`}
            meta={`${d.fragments.length} fragments, ${d.tokens} tokens`}
          >
            <Pre>{d.content}</Pre>
          </Step>,
        ];
      }
      case "error":
        return [
          <Step key={i} title={`Error: ${event.data.code}`}>
            <Pre>{event.data.message}</Pre>
          </Step>,
        ];
      default:
        return [];
    }
  });
  if (!steps.length) return <p className="text-sm text-fg-muted">Nothing has happened yet.</p>;
  return <ol className="space-y-2">{steps}</ol>;
}
