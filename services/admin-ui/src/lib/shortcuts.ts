import { useEffect, useRef, useSyncExternalStore } from "react";

import { GO_TARGETS, goKeys } from "@/lib/nav";

export interface Shortcut {
  id: string;
  /** In `Kbd`'s notation: a space between the steps of a sequence, `+` within a chord. */
  keys: string;
  description: string;
  group: "Navigation" | "General";
  /**
   * Made of character keys alone. These never fire while a field has focus,
   * and the shortcuts dialog can turn them off (WCAG 2.2, 2.1.4).
   */
  singleKey: boolean;
}

/**
 * Every shortcut, in the order the shortcuts dialog and the help page list
 * them. The dialog, the help page, the tooltips and the palette hints all
 * render from this, so none of them can drift from what the keys do.
 */
export const SHORTCUTS: Shortcut[] = [
  {
    id: "palette",
    keys: "mod+k",
    description: "Open or close the command palette",
    group: "General",
    singleKey: false,
  },
  ...GO_TARGETS.map((item) => ({
    id: `go-${item.goKey}`,
    keys: goKeys(item),
    description: `Go to ${item.label}`,
    group: "Navigation" as const,
    singleKey: true,
  })),
  { id: "page-search", keys: "/", description: "Focus the page's search field", group: "General", singleKey: true },
  { id: "sidebar", keys: "[", description: "Collapse or expand the sidebar", group: "General", singleKey: true },
  { id: "shortcuts", keys: "?", description: "Show keyboard shortcuts", group: "General", singleKey: true },
  {
    id: "close",
    keys: "esc",
    description: "Close the open dialog, palette or drawer",
    group: "General",
    singleKey: false,
  },
];

export const shortcutKeys = (id: string): string | undefined => SHORTCUTS.find((s) => s.id === id)?.keys;

/** How long the second key of a `G` sequence may wait for the first. */
export const SEQUENCE_WINDOW_MS = 1000;

export type ShortcutAction =
  | { kind: "palette" }
  | { kind: "go"; href: string }
  | { kind: "page-search" }
  | { kind: "sidebar" }
  | { kind: "shortcuts" };

export interface KeyInput {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey: boolean;
  repeat?: boolean;
  isComposing?: boolean;
  keyCode?: number;
  target: EventTarget | null;
}

const MODIFIERS = new Set(["Shift", "Control", "Alt", "Meta", "CapsLock", "Fn"]);

// Esc is not here: every overlay is a Radix primitive that closes itself on it.
const CHARACTER_OWNERS = [
  "input",
  "textarea",
  "select",
  '[contenteditable=""]',
  '[contenteditable="true"]',
  // Radix menus and listboxes use letters for typeahead, and an open dialog
  // owns the keyboard until it closes.
  '[role="menu"]',
  '[role="listbox"]',
  '[role="combobox"]',
  '[role="dialog"]',
].join(", ");

/** True where a character key belongs to the focused element, not to the shell. */
export function ownsCharacterKeys(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  if (target.closest(CHARACTER_OWNERS)) return true;
  return target instanceof HTMLElement && target.isContentEditable;
}

/**
 * Turns key presses into shortcut actions. It holds the one piece of state a
 * sequence needs, the time of a pending `G`, so each listener makes its own.
 */
export function createShortcutReader() {
  let pendingG: number | null = null;

  return function read(event: KeyInput, now: number, singleKeysOn: boolean): ShortcutAction | null {
    // 229 is the keyCode browsers report for a key that an IME is consuming.
    if (event.isComposing || event.keyCode === 229) return null;
    if (MODIFIERS.has(event.key)) return null;

    // The palette works everywhere, fields included, and cannot be turned off.
    if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === "k") {
      pendingG = null;
      return { kind: "palette" };
    }
    if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) {
      pendingG = null;
      return null;
    }
    if (!singleKeysOn || ownsCharacterKeys(event.target)) {
      pendingG = null;
      return null;
    }

    const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
    const sequence = pendingG !== null && now - pendingG <= SEQUENCE_WINDOW_MS;
    pendingG = null;
    if (sequence) {
      const target = GO_TARGETS.find((item) => item.goKey === key);
      if (target) return { kind: "go", href: target.href };
    }

    switch (key) {
      case "g":
        pendingG = now;
        return null;
      case "/":
        return { kind: "page-search" };
      case "[":
        return { kind: "sidebar" };
      case "?":
        return { kind: "shortcuts" };
      default:
        return null;
    }
  };
}

/**
 * One keydown listener on the document for the whole admin UI. `onAction`
 * returns false when it did nothing, so the key keeps its usual meaning: `/`
 * on a page without a search field still reaches the browser.
 */
export function useShortcuts(onAction: (action: ShortcutAction) => boolean | void): void {
  const latest = useRef(onAction);
  useEffect(() => {
    latest.current = onAction;
  });

  useEffect(() => {
    const read = createShortcutReader();
    const onKeyDown = (event: KeyboardEvent) => {
      // Read per press, and only ever in the browser: nothing about the
      // setting is rendered on the server, so it cannot mismatch on hydration.
      const action = read(event, Date.now(), readSingleKeysOn());
      if (action && latest.current(action) !== false) event.preventDefault();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);
}

// --- The single-key off switch -------------------------------------------

export const SINGLE_KEYS_STORAGE_KEY = "opencg_single_key_shortcuts";
const CHANGE_EVENT = "opencg:single-key-shortcuts";

// Storage can be unavailable (privacy modes, a full quota). The choice then
// lasts until the page reloads rather than not applying at all.
let unstoredChoice = true;

export function readSingleKeysOn(): boolean {
  try {
    return window.localStorage.getItem(SINGLE_KEYS_STORAGE_KEY) !== "off";
  } catch {
    return unstoredChoice;
  }
}

export function writeSingleKeysOn(on: boolean): void {
  unstoredChoice = on;
  try {
    if (on) window.localStorage.removeItem(SINGLE_KEYS_STORAGE_KEY);
    else window.localStorage.setItem(SINGLE_KEYS_STORAGE_KEY, "off");
  } catch {
    // Kept in memory instead; see unstoredChoice.
  }
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener("storage", onChange);
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => {
    window.removeEventListener("storage", onChange);
    window.removeEventListener(CHANGE_EVENT, onChange);
  };
}

/** The setting, as React state. The server, and the first client render, see "on". */
export function useSingleKeysOn(): boolean {
  return useSyncExternalStore(subscribe, readSingleKeysOn, () => true);
}
