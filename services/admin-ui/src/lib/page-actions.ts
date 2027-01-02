"use client";

// Page actions: the palette's commands for the page in front of you. A page
// component registers a handler next to the dialog it opens, and the palette
// command with the same ID calls it. A command with no handler (the page
// can't do that now, say) says so rather than doing nothing.
import { useEffect, useRef } from "react";
import { toast } from "sonner";

const handlers = new Map<string, () => void>();

/** Runs the handler a page registered for `id`. False when none is registered. */
export function runPageAction(id: string): boolean {
  const handler = handlers.get(id);
  if (!handler) return false;
  handler();
  return true;
}

/** The palette's side: runs the action, or says it isn't available here. */
export function dispatchPageAction(id: string): void {
  if (!runPageAction(id)) toast.message("That action isn't available here right now.");
}

/** Registers `handler` for `id` while the calling component is mounted; pass `null` when it can't run. */
export function usePageAction(id: string, handler: (() => void) | null): void {
  const ref = useRef(handler);
  useEffect(() => {
    ref.current = handler;
  });
  const available = handler !== null;
  useEffect(() => {
    if (!available) return;
    handlers.set(id, () => ref.current?.());
    return () => {
      handlers.delete(id);
    };
  }, [id, available]);
}
