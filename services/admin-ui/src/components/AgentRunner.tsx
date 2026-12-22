"use client";

import { Check, Copy, Eye } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { SandboxEvent, SandboxModel } from "@opencg/shared";

import { AgentReport } from "@/components/AgentReport";
import { AgentRunForm, DEFAULT_AGENTS, type AgentExample, type AgentSpec } from "@/components/AgentRunForm";
import { ContextGathered } from "@/components/ContextGathered";
import { ContextWindowView } from "@/components/ContextWindowView";
import { CostValue } from "@/components/CostValue";
import { NavigationPath } from "@/components/NavigationPath";
import { SandboxStates, type SandboxStateKind } from "@/components/SandboxStates";
import { StepTimeline } from "@/components/StepTimeline";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { agentFailure, agentView, conceptOfLabel, contextUse, gatheredContext, type AgentRunView } from "@/lib/agent";
import { summarizeCost } from "@/lib/cost";
import { readSandboxStream, retryAfterSeconds, traceJson } from "@/lib/sandbox";
import { useSandboxModels } from "@/lib/sandbox-models";
import { useCopy } from "@/lib/use-copy";

type Tab = "gathered" | "steps" | "navigation" | "context";
type Status = "idle" | "running" | "done" | "stopped" | "failed";

/** The inspector is a full-screen sheet below the `lg` breakpoint, and a side column above it. */
const isNarrow = () => typeof window !== "undefined" && !window.matchMedia("(min-width: 1024px)").matches;

const NO_GRAPH = { nodes: [], edges: [], omitted_nodes: 0, omitted_edges: 0 };

/** The Agent page: the run on the left, the inspector on the right (add-agent-sandbox D9). */
export function AgentRunner({ examples, initialEvents, initialStatus, initialModels }: { examples?: readonly AgentExample[]; initialEvents?: SandboxEvent[]; initialStatus?: Status; initialModels?: readonly SandboxModel[] }) {
  const { models, modelId, setModelId } = useSandboxModels(initialModels);
  const [goal, setGoal] = useState("");
  const [input, setInput] = useState("");
  const [events, setEvents] = useState<SandboxEvent[]>(initialEvents ?? []);
  const [status, setStatus] = useState<Status>(initialStatus ?? "idle");
  const [failure, setFailure] = useState<{ kind: SandboxStateKind; retryAfter?: number | null; message?: string } | null>(null);
  const [tab, setTab] = useState<Tab>("gathered");
  const [agents, setAgents] = useState<AgentSpec[]>([...DEFAULT_AGENTS]);
  const [citedFragment, setCitedFragment] = useState<string | null>(null);
  const [citedNode, setCitedNode] = useState<string | null>(null);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [callIndex, setCallIndex] = useState<number | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  const view = agentView(events);
  const running = status === "running";

  useEffect(() => {
    if (citedFragment) document.getElementById(`fragment-${citedFragment}`)?.scrollIntoView?.({ block: "nearest" });
    if (citedNode) document.getElementById(`node-${citedNode}`)?.scrollIntoView?.({ block: "nearest" });
  }, [citedFragment, citedNode, tab, sheetOpen]);

  const run = useCallback(async () => {
    const text = goal.trim();
    if (!text || abort.current) return;
    const controller = new AbortController();
    abort.current = controller;
    setEvents([]);
    setFailure(null);
    setStatus("running");
    setCitedFragment(null);
    setCitedNode(null);
    setSelectedNode(null);
    setCallIndex(null);
    setTab("gathered");
    try {
      const response = await fetch("/api/proxy/sandbox/agent", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ goal: text, input: input.trim() ? input : null, ...(modelId ? { model: modelId } : {}), agents: agents.filter((a) => a.name.trim()).map((a) => ({ name: a.name.trim(), description: a.description.trim() })) }),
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
          // Not JSON: the generic message applies.
        }
        setFailure(agentFailure(response.status, code, message, retryAfterSeconds(response.headers.get("retry-after"))));
        setStatus("failed");
        return;
      }
      await readSandboxStream(response.body, (event) => setEvents((all) => [...all, event]));
      setStatus("done");
    } catch (error) {
      if (controller.signal.aborted) setStatus("stopped");
      else {
        setFailure({ kind: "provider_error", message: error instanceof Error ? error.message : undefined });
        setStatus("failed");
      }
    } finally {
      abort.current = null;
    }
  }, [goal, input, agents, modelId]);

  const cite = (label: string, kind: "fragment" | "node") => {
    if (kind === "fragment") {
      setCitedFragment(label);
      setCitedNode(null);
      setTab("gathered");
    } else {
      setCitedNode(label);
      setCitedFragment(null);
      setTab("navigation");
    }
    setSheetOpen(isNarrow());
  };

  const use = contextUse(view.report);
  const gathered = gatheredContext(view);
  const known = new Set([...view.fragments.map((f) => f.label), ...(view.graph?.nodes ?? []).flatMap((n) => (n.label ? [n.label] : []))]);

  const inspector = events.length ? (
    <Tabs value={tab} onValueChange={(v) => setTab(v as Tab)} className="space-y-3">
      <TabsList>
        <TabsTrigger value="gathered">Context gathered</TabsTrigger>
        <TabsTrigger value="steps">Plan and steps</TabsTrigger>
        <TabsTrigger value="navigation">Navigation</TabsTrigger>
        <TabsTrigger value="context">Context window</TabsTrigger>
      </TabsList>
      <TabsContent value="gathered">
        <ContextGathered
          groups={gathered}
          use={use}
          explanations={view.explanations}
          allNodes={view.graph?.nodes ?? []}
          highlighted={citedFragment ?? citedNode}
          planned={Boolean(view.report)}
        />
      </TabsContent>
      <TabsContent value="steps">
        <StepTimeline plans={view.plans} steps={view.steps} />
      </TabsContent>
      <TabsContent value="navigation">
        <NavigationPath
          graph={view.graph ?? NO_GRAPH}
          fragments={view.fragments}
          highlightedLabel={citedNode ?? citedFragment}
          selectedId={selectedNode ?? (citedNode ? conceptOfLabel(view.graph, citedNode) : null)}
          onSelectNode={(id) => {
            setSelectedNode(id);
            setCitedNode(null);
          }}
          onSelectFragment={(label) => cite(label, "fragment")}
        />
      </TabsContent>
      <TabsContent value="context">
        <ContextTab view={view} index={callIndex} onIndex={setCallIndex} />
      </TabsContent>
    </Tabs>
  ) : (
    <p className="text-sm text-fg-muted">Run an agent to inspect its plan, steps and path.</p>
  );

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,32rem)]">
      <section aria-label="Run" className="min-w-0 space-y-4">
        <div role="note" className="space-y-1 rounded-md border bg-surface-subtle p-3 text-sm">
          <p className="font-medium">This simulates an orchestrator agent.</p>
          <p className="text-fg-muted">
            openCG lookups run for real, as you. Actions are simulated: they are recorded and never executed, because the harness that would carry them out sits outside openCG. What to watch is how the agent finds the right context for the goal and turns it into a plan.
          </p>
        </div>
        <p className="text-xs text-fg-muted">An agent’s plan comes from a model and may be wrong. Check the context it relied on.</p>
        <AgentRunForm
          goal={goal}
          input={input}
          running={running}
          onGoalChange={setGoal}
          onInputChange={setInput}
          onRun={() => void run()}
          onStop={() => abort.current?.abort()}
          agents={agents}
          onAgentsChange={setAgents}
          examples={examples}
          models={models}
          modelId={modelId}
          onModelChange={setModelId}
        />
        {failure ? <SandboxStates kind={failure.kind} retryAfterSeconds={failure.retryAfter} message={failure.message} subject="run" /> : null}
        {view.error && !failure ? <SandboxStates kind="provider_error" message={view.error.message} subject="run" /> : null}
        {running ? <p className="text-sm text-fg-muted" role="status">Working on it…</p> : null}
        {status === "stopped" ? (
          <p className="text-sm" role="status">
            {`Stopped by you after ${view.steps.length} step${view.steps.length === 1 ? "" : "s"}. The steps so far are in the inspector.`}
          </p>
        ) : null}
        {view.report ? <AgentReport report={view.report} onCite={cite} known={known} modelLabel={view.modelLabel} /> : null}
        {events.length ? (
          <>
            <Footer view={view} trace={traceJson(events)} />
            <Button type="button" variant="outline" size="sm" className="lg:hidden" onClick={() => setSheetOpen(true)}>
              <Eye className="h-4 w-4" aria-hidden />
              Inspect
            </Button>
          </>
        ) : status === "idle" ? (
          <p className="text-sm text-fg-muted">Pick an example goal or write your own, then select Run.</p>
        ) : null}
      </section>

      <aside aria-label="Inspector" className="hidden min-w-0 lg:block">
        <div className="sticky top-4 space-y-3">{inspector}</div>
      </aside>

      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetContent side="bottom" className="h-full overflow-auto lg:hidden">
          <SheetTitle>Inspector</SheetTitle>
          <SheetDescription className="sr-only">The plan and steps, navigation path, sources and context window of the run.</SheetDescription>
          <div className="mt-4">{inspector}</div>
        </SheetContent>
      </Sheet>
    </div>
  );
}

function Footer({ view, trace }: { view: AgentRunView; trace: string }) {
  const { copied, copy } = useCopy(trace);
  const { usage, budget } = view;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-muted" data-testid="agent-footer">
      <span>{budget.max != null ? `${budget.used} of ${budget.max} steps` : `${budget.used} steps`}</span>
      {view.model ? <span>{view.model}</span> : null}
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
  );
}

function ContextTab({ view, index, onIndex }: { view: AgentRunView; index: number | null; onIndex: (i: number) => void }) {
  if (!view.contexts.length) return <p className="text-sm text-fg-muted">The model’s context appears once it has been called.</p>;
  const chosen = Math.min(index ?? view.contexts.length - 1, view.contexts.length - 1);
  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <label htmlFor="agent-call" className="text-sm font-medium">
          Model call
        </label>
        <select
          id="agent-call"
          value={chosen}
          onChange={(e) => onIndex(Number(e.target.value))}
          className="w-full rounded-md border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {view.contexts.map((c, i) => (
            <option key={i} value={i}>
              {`Call ${c.turn}`}
            </option>
          ))}
        </select>
      </div>
      <ContextWindowView context={view.contexts[chosen]} />
    </div>
  );
}
