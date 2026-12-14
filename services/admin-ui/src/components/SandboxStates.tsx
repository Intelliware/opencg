import { Clock, MessageSquareText, ServerOff, TriangleAlert, Users } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { EmptyState } from "@/components/EmptyState";
import { Button } from "@/components/ui/button";

export type SandboxStateKind = "empty" | "not_configured" | "rate_limited" | "busy" | "refused" | "provider_error";

export interface SandboxStatesProps {
  kind: SandboxStateKind;
  /** `rate_limited`: when the next question is allowed. */
  retryAfterSeconds?: number | null;
  /** `refused` and `provider_error`: the pipeline's message. Shown as text. */
  message?: string;
  /** `empty`: example questions; picking one asks it. */
  examples?: readonly string[];
  onExample?: (question: string) => void;
  /** The Agent page words the refusals for runs rather than questions. */
  subject?: "question" | "run";
}

/** The generic first-visit questions, used when no demo pack is seeded. */
export const GENERIC_EXAMPLES = [
  "What does our catalogue say about how we handle customer data?",
  "Which documents describe the onboarding process?",
  "Summarise what we know about our main integrations, and cite the sources.",
] as const;

function wait(seconds: number | null | undefined): string {
  if (seconds == null) return "a little while";
  if (seconds < 90) return `${seconds} second${seconds === 1 ? "" : "s"}`;
  const minutes = Math.ceil(seconds / 60);
  return `${minutes} minutes`;
}

/** Every state the page shows besides a conversation (design D11). */
export function SandboxStates({ kind, retryAfterSeconds, message, examples = GENERIC_EXAMPLES, onExample, subject = "question" }: SandboxStatesProps) {
  if (kind === "empty") {
    return (
      <EmptyState
        title="Ask about your catalogue"
        description="You will see the answer, the tools the model called, the context it read and which document each citation came from."
        icon={MessageSquareText}
      >
        <ul className="flex w-full max-w-md flex-col gap-2">
          {examples.map((example) => (
            <li key={example}>
              <Button type="button" variant="outline" className="h-auto w-full justify-start whitespace-normal py-2 text-left" onClick={() => onExample?.(example)}>
                {example}
              </Button>
            </li>
          ))}
        </ul>
      </EmptyState>
    );
  }
  const states: Record<Exclude<SandboxStateKind, "empty">, { icon: typeof Clock; title: string; body: ReactNode }> = {
    not_configured: {
      icon: ServerOff,
      title: "The answer sandbox isn’t set up",
      body: (
        <>
          It needs a chat model. Set <code className="font-mono">OPENCG__PROVIDERS__CHAT__ADAPTER=ollama</code> and a
          model that supports tool calling, and leave <code className="font-mono">OPENCG__SANDBOX__ENABLED</code> on.
          See the <Link href="/help" className="underline">help page</Link> for the full steps.
        </>
      ),
    },
    rate_limited: {
      icon: Clock,
      title: subject === "run" ? "You’ve run a lot of agents" : "You’ve asked a lot of questions",
      body: `The hourly limit is reached. Try again in ${wait(retryAfterSeconds)}.`,
    },
    busy: {
      icon: Users,
      title: subject === "run" ? "A run is already in progress" : "A question is already running",
      body:
        subject === "run"
          ? "You can have one chat question or agent run in flight at a time. Wait for it to finish, or stop it, then run again."
          : "You can have one question in flight at a time. Wait for it to finish, or stop it, then ask again.",
    },
    refused: {
      icon: TriangleAlert,
      title: "The request was refused",
      body: message || "You aren’t allowed to use the answer sandbox.",
    },
    provider_error: {
      icon: TriangleAlert,
      title: "The model didn’t answer",
      body: message || "The chat provider returned an error. Try again in a moment.",
    },
  };
  const state = states[kind];
  return (
    <div role="alert" className="flex items-start gap-3 rounded-md border bg-surface-subtle p-4 text-sm">
      <state.icon className="mt-0.5 h-4 w-4 shrink-0 text-fg-muted" aria-hidden />
      <div className="space-y-1">
        <p className="font-medium">{state.title}</p>
        <p className="text-fg-muted">{state.body}</p>
      </div>
    </div>
  );
}
