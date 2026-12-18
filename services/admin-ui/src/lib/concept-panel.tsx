"use client";

// The concept panel's state lives in the URL as `concept=<id>`, written with the
// History API: Next's App Router keeps useSearchParams in step with pushState and
// replaceState without a navigation, so the page behind the panel never reloads.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";

/** Concepts the panel's Back control remembers. */
export const PANEL_HISTORY = 10;

export interface ConceptPanelApi {
  /** The concept the panel shows, or null when it is closed. */
  conceptId: string | null;
  canGoBack: boolean;
  /** Open the panel from a concept name; focus returns to `opener` on close. */
  open: (conceptId: string, opener?: HTMLElement | null) => void;
  /** Show another concept inside the open panel, remembering this one. */
  swap: (conceptId: string) => void;
  /** Return to the concept shown before the last swap. */
  back: () => void;
  close: () => void;
  /** Before a navigation that keeps the panel open: Close then only removes `concept`. */
  detachHistory: () => void;
  /** The element to return focus to when the panel closes. */
  opener: () => HTMLElement | null;
  /** True inside a provider: outside one, concept names stay plain links. */
  available?: boolean;
}

const noop = () => {};

// Outside a provider (stories, unit tests) the panel never opens.
const ConceptPanelContext = createContext<ConceptPanelApi>({
  conceptId: null,
  canGoBack: false,
  open: noop,
  swap: noop,
  back: noop,
  close: noop,
  detachHistory: noop,
  opener: () => null,
});

export const useConceptPanel = (): ConceptPanelApi => useContext(ConceptPanelContext);

/** The current URL with `concept` set, or removed for null. */
export function urlWithConcept(conceptId: string | null): string {
  const qs = new URLSearchParams(window.location.search);
  if (conceptId) qs.set("concept", conceptId);
  else qs.delete("concept");
  const query = qs.toString();
  return `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`;
}

export function ConceptPanelProvider({ children }: { children: React.ReactNode }) {
  const conceptId = useSearchParams().get("concept");
  const [stack, setStack] = useState<string[]>([]);
  // True while the history entry the panel opened is the current one, so Close
  // can step back over it; false for a link opened with the panel already open.
  const pushed = useRef(false);
  const openerRef = useRef<HTMLElement | null>(null);

  // Browser Back (or any URL change) closed the panel: forget its history.
  useEffect(() => {
    if (conceptId) return;
    pushed.current = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the URL is the source of truth; this clears the panel's own history when the URL closes it
    setStack([]);
  }, [conceptId]);

  const open = useCallback(
    (id: string, opener?: HTMLElement | null) => {
      openerRef.current = opener ?? (document.activeElement as HTMLElement | null);
      if (id === conceptId) return;
      setStack([]);
      if (conceptId) {
        window.history.replaceState(null, "", urlWithConcept(id));
      } else {
        window.history.pushState(null, "", urlWithConcept(id));
        pushed.current = true;
      }
    },
    [conceptId],
  );

  const swap = useCallback(
    (id: string) => {
      if (!conceptId || id === conceptId) return;
      setStack((prev) => [conceptId, ...prev].slice(0, PANEL_HISTORY));
      window.history.replaceState(null, "", urlWithConcept(id));
    },
    [conceptId],
  );

  const back = useCallback(() => {
    const [previous, ...rest] = stack;
    if (!previous) return;
    setStack(rest);
    window.history.replaceState(null, "", urlWithConcept(previous));
  }, [stack]);

  const close = useCallback(() => {
    setStack([]);
    if (pushed.current) {
      pushed.current = false;
      window.history.back();
    } else {
      window.history.replaceState(null, "", urlWithConcept(null));
    }
  }, []);

  const detachHistory = useCallback(() => {
    pushed.current = false;
    setStack([]);
  }, []);

  const value = useMemo<ConceptPanelApi>(
    () => ({
      conceptId,
      canGoBack: stack.length > 0,
      open,
      swap,
      back,
      close,
      detachHistory,
      opener: () => openerRef.current,
      available: true,
    }),
    [conceptId, stack.length, open, swap, back, close, detachHistory],
  );

  return <ConceptPanelContext.Provider value={value}>{children}</ConceptPanelContext.Provider>;
}
