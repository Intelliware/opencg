"use client";

import { Eye, Send, Square } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import type { SandboxEvent, SandboxModel } from "@opencg/shared";

import { ContextFunnel } from "@/components/ContextFunnel";
import { ContextGraph } from "@/components/ContextGraph";
import { ContextWindowView } from "@/components/ContextWindowView";
import { ModelPicker } from "@/components/ModelPicker";
import { SandboxAnswer } from "@/components/SandboxAnswer";
import { SandboxStates, type SandboxStateKind } from "@/components/SandboxStates";
import { SandboxTimeline } from "@/components/SandboxTimeline";
import { SourceFragmentCard } from "@/components/SourceFragmentCard";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  fragmentExplanations,
  fragmentsOfNode,
  nodesOfFragment,
  readSandboxStream,
  retryAfterSeconds,
  traceJson,
  turnView,
} from "@/lib/sandbox";
import { useSandboxModels } from "@/lib/sandbox-models";

const MAX_HISTORY_TURNS = 6;

/** The inspector is a full-screen sheet below the `lg` breakpoint, and a side column above it. */
const isNarrow = () => typeof window !== "undefined" && !window.matchMedia("(min-width: 1024px)").matches;

interface Turn {
  id: number;
  question: string;
  events: SandboxEvent[];
  status: "streaming" | "done" | "stopped" | "failed";
  /** Set when the request itself was refused or the stream broke. */
  failure: { kind: SandboxStateKind; retryAfter?: number | null; message?: string } | null;
}

type Tab = "reasoning" | "context" | "graph" | "sources";

/** What the user chose to look at: a concept in the Graph tab or a fragment in Sources. */
type Selection = { kind: "node"; id: string } | { kind: "fragment"; label: string } | null;

const NO_GRAPH = { nodes: [], edges: [], omitted_nodes: 0, omitted_edges: 0 };

function failureOf(status: number, code: string | undefined, message: string | undefined, retryAfter: number | null): Turn["failure"] {
  if (status === 503 && code === "sandbox_unavailable") return { kind: "not_configured" };
  if (status === 429) return { kind: "rate_limited", retryAfter };
  if (status === 409) return { kind: "busy" };
  if (status === 401 || status === 403) return { kind: "refused", message };
  if (code === "sandbox_limiter_unavailable") return { kind: "provider_error", message };
  return { kind: "provider_error", message };
}

/** The Chat page: the conversation on the left, the inspector for the selected answer on the right (design D11). */
export function SandboxChat({ examples, initialModels }: { examples?: readonly string[]; initialModels?: readonly SandboxModel[] }) {
  const { models, modelId, setModelId } = useSandboxModels(initialModels);
  const modelRef = useRef<string | null>(null);
  modelRef.current = modelId;
  const [turns, setTurns] = useState<Turn[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [tab, setTab] = useState<Tab>("reasoning");
  const [selection, setSelection] = useState<Selection>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [question, setQuestion] = useState("");
  const abort = useRef<AbortController | null>(null);
  const nextId = useRef(1);
  const turnsRef = useRef<Turn[]>([]);
  turnsRef.current = turns;

  useEffect(() => () => abort.current?.abort(), []);

  useEffect(() => {
    if (selection?.kind === "fragment") document.getElementById(`fragment-${selection.label}`)?.scrollIntoView?.({ block: "nearest" });
  }, [selection, tab, sheetOpen]);

  const patch = useCallback((id: number, change: (turn: Turn) => Turn) => {
    setTurns((all) => all.map((t) => (t.id === id ? change(t) : t)));
  }, []);

  const ask = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || abort.current) return;
      const history = turnsRef.current
        .filter((t) => t.status === "done")
        .slice(-MAX_HISTORY_TURNS)
        .flatMap((t) => {
          const answer = turnView(t.events).answer;
          return answer ? [{ question: t.question, answer: answer.text }] : [];
        });
      const id = nextId.current++;
      const controller = new AbortController();
      abort.current = controller;
      setTurns((all) => [...all, { id, question: trimmed, events: [], status: "streaming", failure: null }]);
      setSelected(id);
      setSelection(null);
      setQuestion("");
      try {
        const response = await fetch("/api/proxy/sandbox/chat", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ question: trimmed, history, ...(modelRef.current ? { model: modelRef.current } : {}) }),
          signal: controller.signal,
        });
        if (!response.ok || !response.body) {
          let code: string | undefined;
          let message: string | undefined;
          try {
            const body = await response.json();
            code = body?.detail?.code;
            message = body?.detail?.message ?? body?.message;
          } catch {
            // Not JSON: the generic message below applies.
          }
          patch(id, (t) => ({
            ...t,
            status: "failed",
            failure: failureOf(response.status, code, message, retryAfterSeconds(response.headers.get("retry-after"))),
          }));
          return;
        }
        await readSandboxStream(response.body, (event) => patch(id, (t) => ({ ...t, events: [...t.events, event] })));
        patch(id, (t) => ({ ...t, status: "done" }));
      } catch (error) {
        if (controller.signal.aborted) patch(id, (t) => ({ ...t, status: "stopped" }));
        else
          patch(id, (t) => ({
            ...t,
            status: "failed",
            failure: { kind: "provider_error", message: error instanceof Error ? error.message : undefined },
          }));
      } finally {
        abort.current = null;
      }
    },
    [patch],
  );

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void ask(question);
  };

  const streaming = turns.some((t) => t.status === "streaming");
  const current = turns.find((t) => t.id === selected) ?? null;
  const view = current ? turnView(current.events) : null;

  const showSource = (id: number, label: string) => {
    setSelected(id);
    setSelection({ kind: "fragment", label });
    setTab("sources");
    setSheetOpen(isNarrow());
  };

  // A chosen concept lights up its fragments, and a chosen fragment its concepts.
  const highlightedLabels = new Set(selection?.kind === "node" ? fragmentsOfNode(view?.graph ?? null, selection.id) : selection ? [selection.label] : []);
  const highlightedNodes = new Set(selection?.kind === "fragment" ? nodesOfFragment(view?.graph ?? null, selection.label) : []);
  const funnel = view ? [...view.explanations.values()].at(-1)?.funnel : undefined;

  const inspector = current && view ? (
    <Tabs value={tab} onValueChange={(v) => setTab(v as Tab)} className="space-y-3">
      <TabsList>
        <TabsTrigger value="reasoning">Reasoning</TabsTrigger>
        <TabsTrigger value="context">Context window</TabsTrigger>
        <TabsTrigger value="graph">Graph</TabsTrigger>
        <TabsTrigger value="sources">Sources</TabsTrigger>
      </TabsList>
      <TabsContent value="reasoning">
        <SandboxTimeline events={current.events} />
      </TabsContent>
      <TabsContent value="context">
        <div className="space-y-4">
          {funnel ? <ContextFunnel funnel={funnel} /> : null}
          {view.context ? (
            <ContextWindowView context={view.context} />
          ) : (
            <p className="text-sm text-fg-muted">The model’s context appears once it has been called.</p>
          )}
        </div>
      </TabsContent>
      <TabsContent value="graph">
        <ContextGraph
          graph={view.graph ?? NO_GRAPH}
          selectedId={selection?.kind === "node" ? selection.id : null}
          highlightedIds={highlightedNodes}
          onSelect={(id) => setSelection(id ? { kind: "node", id } : null)}
        />
      </TabsContent>
      <TabsContent value="sources">
        <SourcesTab
          turn={current}
          highlighted={highlightedLabels}
          onSelect={(label) => setSelection((now) => (now?.kind === "fragment" && now.label === label ? null : { kind: "fragment", label }))}
        />
      </TabsContent>
    </Tabs>
  ) : (
    <p className="text-sm text-fg-muted">Ask a question, then pick an answer to inspect.</p>
  );

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,28rem)]">
      <section aria-label="Conversation" className="min-w-0 space-y-4">
        <p className="text-xs text-fg-muted">Answers come from a model and may be wrong. Check the sources.</p>
        {turns.length === 0 ? (
          <SandboxStates kind="empty" examples={examples} onExample={(q) => void ask(q)} />
        ) : (
          <ol className="space-y-6" aria-live="polite">
            {turns.map((turn) => {
              const tv = turnView(turn.events);
              return (
                <li key={turn.id} className="space-y-2">
                  <p className="whitespace-pre-wrap break-words rounded-md bg-muted px-3 py-2 text-sm font-medium">{turn.question}</p>
                  <div className="space-y-2 px-1">
                    {turn.failure ? (
                      <SandboxStates kind={turn.failure.kind} retryAfterSeconds={turn.failure.retryAfter} message={turn.failure.message} />
                    ) : tv.error ? (
                      <SandboxStates kind="provider_error" message={tv.error.message} />
                    ) : tv.answer ? (
                      <SandboxAnswer
                        answer={tv.answer}
                        fragments={tv.fragments}
                        model={tv.modelLabel}
                        usage={tv.usage}
                        trace={traceJson(turn.events)}
                        onCite={(label) => showSource(turn.id, label)}
                      />
                    ) : turn.status === "stopped" ? (
                      <p className="text-sm text-fg-muted">Stopped.</p>
                    ) : (
                      <p className="text-sm text-fg-muted">Working on it…</p>
                    )}
                    {turn.events.length ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        aria-pressed={selected === turn.id}
                        onClick={() => {
                          setSelected(turn.id);
                          setSheetOpen(isNarrow());
                        }}
                      >
                        <Eye className="h-4 w-4" aria-hidden />
                        Inspect
                      </Button>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ol>
        )}
        <form onSubmit={submit} className="space-y-2">
          <label htmlFor="sandbox-question" className="text-sm font-medium">
            Your question
          </label>
          <textarea
            id="sandbox-question"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                void ask(question);
              }
            }}
            rows={3}
            maxLength={2000}
            className="w-full rounded-md border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
          <ModelPicker id="chat-model" models={models} value={modelId} onChange={setModelId} disabled={streaming} />
          <div className="flex flex-wrap gap-2">
            {streaming ? (
              <Button type="button" variant="outline" onClick={() => abort.current?.abort()}>
                <Square className="h-4 w-4" aria-hidden />
                Stop
              </Button>
            ) : (
              <Button type="submit" disabled={!question.trim()}>
                <Send className="h-4 w-4" aria-hidden />
                Ask
              </Button>
            )}
            <Button
              type="button"
              variant="ghost"
              disabled={streaming || turns.length === 0}
              onClick={() => {
                setTurns([]);
                setSelected(null);
                setSelection(null);
              }}
            >
              New conversation
            </Button>
          </div>
        </form>
      </section>

      <aside aria-label="Inspector" className="hidden min-w-0 lg:block">
        <div className="sticky top-4 space-y-3">{inspector}</div>
      </aside>

      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetContent side="bottom" className="h-full overflow-auto lg:hidden">
          <SheetTitle>Inspector</SheetTitle>
          <SheetDescription className="sr-only">The reasoning, context window, graph and sources of the selected answer.</SheetDescription>
          <div className="mt-4">{inspector}</div>
        </SheetContent>
      </Sheet>
    </div>
  );
}

function SourcesTab({
  turn,
  highlighted,
  onSelect,
}: {
  turn: Turn;
  highlighted: ReadonlySet<string>;
  onSelect: (label: string) => void;
}) {
  const answer = turnView(turn.events).answer;
  const citedLabels = new Set(answer?.citations.map((c) => c.label) ?? []);
  const groups = turn.events.flatMap((e) => (e.event === "tool_result" ? [e.data] : []));
  const reasons = fragmentExplanations(turnView(turn.events).explanations.values());
  const seen = new Set<string>();
  if (!groups.length) return <p className="text-sm text-fg-muted">No fragments were retrieved.</p>;
  return (
    <div className="space-y-4">
      {groups.map((group) => {
        const fresh = group.fragments.filter((f) => !seen.has(f.label));
        fresh.forEach((f) => seen.add(f.label));
        return (
          <section key={group.call_id} aria-label={`Fragments from ${group.tool} ${group.call_id}`} className="space-y-2">
            <h3 className="text-sm font-semibold">
              {group.tool} <span className="font-mono text-xs font-normal text-fg-muted">{group.call_id}</span>
            </h3>
            {fresh.length ? (
              <ul className="space-y-2">
                {fresh.map((f) => (
                  <SourceFragmentCard
                    key={f.label}
                    fragment={f}
                    cited={citedLabels.has(f.label)}
                    highlighted={highlighted.has(f.label)}
                    auditId={group.audit_id}
                    reason={reasons.get(f.label)}
                    onSelect={() => onSelect(f.label)}
                  />
                ))}
              </ul>
            ) : (
              <p className="text-xs text-fg-muted">{group.outcome === "error" ? `Error: ${group.error_code ?? "unknown"}` : "No new fragments."}</p>
            )}
          </section>
        );
      })}
    </div>
  );
}
