"use client";

import { Play, Square } from "lucide-react";
import type { FormEvent } from "react";
import type { SandboxModel } from "@opencg/shared";

import { ModelPicker } from "@/components/ModelPicker";
import { Button } from "@/components/ui/button";

export interface AgentExample {
  goal: string;
  input?: string;
}

/** First-visit examples: orchestration goals, the last in the style of the demo packs. */
export const AGENT_EXAMPLES: readonly AgentExample[] = [
  { goal: "Staff report a data-handling incident. Plan the work: which policies apply, who must be told, and which agents should do what?" },
  { goal: "Plan the onboarding of a new corporate client: which documents, checks and approvals apply, and which agents should do what?" },
  {
    goal: "A client asked to move $250,000 from their wealth account to an external bank. Plan the work: which checks, approvals and fees apply, and which agents should do what?",
    input: '{\n  "type": "wire",\n  "amount_usd": 250000,\n  "from": "wealth account",\n  "to": "external bank",\n  "client_risk": "standard"\n}',
  },
];

export interface AgentSpec {
  name: string;
  description: string;
}

/** The downstream agents the form starts with; the user edits the list. */
export const DEFAULT_AGENTS: readonly AgentSpec[] = [
  { name: "payments-agent", description: "Can hold, release or flag payments." },
  { name: "notify-agent", description: "Can send notifications to staff or clients." },
  { name: "case-agent", description: "Can open and update cases." },
];

export const MAX_AGENTS = 20;

export interface AgentRunFormProps {
  goal: string;
  input: string;
  running: boolean;
  onGoalChange: (goal: string) => void;
  onInputChange: (input: string) => void;
  onRun: () => void;
  onStop: () => void;
  agents?: readonly AgentSpec[];
  onAgentsChange?: (agents: AgentSpec[]) => void;
  examples?: readonly AgentExample[];
  maxGoalChars?: number;
  maxInputChars?: number;
  /** The tenant's models; the picker shows nothing when empty. */
  models?: readonly SandboxModel[];
  modelId?: string | null;
  onModelChange?: (id: string) => void;
}

const FIELD =
  "w-full rounded-md border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

/** The goal, the input the agent works on, and Run or Stop. All text is plain: nothing here is parsed as markup. */
export function AgentRunForm({
  goal,
  input,
  running,
  onGoalChange,
  onInputChange,
  onRun,
  onStop,
  agents = DEFAULT_AGENTS,
  onAgentsChange,
  examples = AGENT_EXAMPLES,
  maxGoalChars = 1000,
  maxInputChars = 20000,
  models = [],
  modelId = null,
  onModelChange = () => {},
}: AgentRunFormProps) {
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!running && goal.trim()) onRun();
  };
  return (
    <form onSubmit={submit} className="space-y-3">
      <div className="space-y-1">
        <label htmlFor="agent-goal" className="text-sm font-medium">
          Goal
        </label>
        <textarea
          id="agent-goal"
          value={goal}
          onChange={(e) => onGoalChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              if (!running && goal.trim()) onRun();
            }
          }}
          rows={3}
          maxLength={maxGoalChars}
          disabled={running}
          className={FIELD}
        />
      </div>
      <div className="space-y-1">
        <label htmlFor="agent-input" className="text-sm font-medium">
          Input (optional)
        </label>
        <textarea
          id="agent-input"
          value={input}
          onChange={(e) => onInputChange(e.target.value)}
          rows={4}
          maxLength={maxInputChars}
          disabled={running}
          aria-describedby="agent-input-note"
          className={`${FIELD} font-mono`}
        />
        <p id="agent-input-note" className="text-xs text-fg-muted">
          The input is used only for this run and is not stored. The agent’s searches may quote it, so those queries appear in the audit log.
        </p>
      </div>
      <ModelPicker id="agent-model" models={models} value={modelId} onChange={onModelChange} disabled={running} />
      <fieldset className="space-y-2" disabled={running}>
        <legend className="text-sm font-medium">Downstream agents</legend>
        <p className="text-xs text-fg-muted">
          The agents the orchestrator may plan work for. They are data for the model, not tools: nothing is sent to them.
        </p>
        <ul className="space-y-2">
          {agents.map((agent, i) => (
            <li key={i} className="grid gap-2 rounded-md border p-2 sm:grid-cols-[10rem_1fr_auto] sm:items-end">
              <div className="space-y-1">
                <label htmlFor={`agent-name-${i}`} className="text-xs font-medium">
                  {`Agent ${i + 1} name`}
                </label>
                <input
                  id={`agent-name-${i}`}
                  value={agent.name}
                  maxLength={80}
                  onChange={(e) => onAgentsChange?.(agents.map((a, j) => (j === i ? { ...a, name: e.target.value } : a)))}
                  className={FIELD}
                />
              </div>
              <div className="space-y-1">
                <label htmlFor={`agent-description-${i}`} className="text-xs font-medium">
                  {`Agent ${i + 1} description`}
                </label>
                <input
                  id={`agent-description-${i}`}
                  value={agent.description}
                  maxLength={300}
                  onChange={(e) => onAgentsChange?.(agents.map((a, j) => (j === i ? { ...a, description: e.target.value } : a)))}
                  className={FIELD}
                />
              </div>
              <Button type="button" variant="ghost" size="sm" onClick={() => onAgentsChange?.(agents.filter((_, j) => j !== i))}>
                Remove
                <span className="sr-only">{` agent ${i + 1}${agent.name ? `, ${agent.name}` : ""}`}</span>
              </Button>
            </li>
          ))}
        </ul>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={agents.length >= MAX_AGENTS}
          onClick={() => onAgentsChange?.([...agents, { name: "", description: "" }])}
        >
          Add agent
        </Button>
        {agents.length >= MAX_AGENTS ? <p className="text-xs text-fg-muted">{`At most ${MAX_AGENTS} agents.`}</p> : null}
      </fieldset>
      <div className="flex flex-wrap gap-2">
        {running ? (
          <Button type="button" variant="outline" onClick={onStop}>
            <Square className="h-4 w-4" aria-hidden />
            Stop
          </Button>
        ) : (
          <Button type="submit" disabled={!goal.trim()}>
            <Play className="h-4 w-4" aria-hidden />
            Run
          </Button>
        )}
      </div>
      {examples.length ? (
        <div className="space-y-1">
          <p className="text-xs font-medium text-fg-muted">Example goals</p>
          <ul className="flex flex-col gap-2">
            {examples.map((example) => (
              <li key={example.goal}>
                <Button
                  type="button"
                  variant="outline"
                  disabled={running}
                  className="h-auto w-full justify-start whitespace-normal py-2 text-left"
                  onClick={() => {
                    onGoalChange(example.goal);
                    onInputChange(example.input ?? "");
                  }}
                >
                  {example.goal}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </form>
  );
}
