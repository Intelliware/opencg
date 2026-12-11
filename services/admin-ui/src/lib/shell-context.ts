"use client";

import { createContext, useContext } from "react";

/** What the shell offers the pages inside it: its overlays, which it owns. */
export interface ShellActions {
  openPalette: () => void;
  openShortcuts: () => void;
}

const noop = () => {};

// Outside the shell (stories, unit tests) the actions do nothing rather than throw.
export const ShellContext = createContext<ShellActions>({ openPalette: noop, openShortcuts: noop });

export const useShell = (): ShellActions => useContext(ShellContext);
