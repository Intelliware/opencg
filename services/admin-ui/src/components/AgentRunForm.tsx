"use client";

import { Play, Square } from "lucide-react";
import type { FormEvent } from "react";

import { Button } from "@/components/ui/button";

export interface AgentExample {
  goal: string;
  input?: string;
}

/** First-visit examples: generic ones, and a payment-approval one in the style of the demo packs. */
export const AGENT_EXAMPLES: readonly AgentExample[] = [
  { goal: "Find the documents that describe our onboarding process and summarise the steps, citing each source." },
  { goal: "Map how our main integrations relate to each other in the knowledge graph, and list what is missing." },
  {
    goal: "Decide whether this payment needs enhanced due diligence, and cite the rule and the fee that apply.",
    input: '{\n  "type": "wire",\n  "amount_usd": 12500,\n  "destination": "overseas",\n  "customer_risk": "standard"\n}',
  },
];

export interface AgentRunFormProps {
  goal: string;
  input: string;
  running: boolean;
  onGoalChange: (goal: string) => void;
  onInputChange: (input: string) => void;
  onRun: () => void;
  onStop: () => void;
  examples?: readonly AgentExample[];
  maxGoalChars?: number;
  maxInputChars?: number;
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
  examples = AGENT_EXAMPLES,
  maxGoalChars = 1000,
  maxInputChars = 20000,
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
