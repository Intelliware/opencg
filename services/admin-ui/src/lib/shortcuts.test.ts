import { fireEvent, render } from "@testing-library/react";
import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { GO_TARGETS } from "./nav";
import {
  CANDIDATE_REVIEW_EVENT,
  type KeyInput,
  SEQUENCE_WINDOW_MS,
  SHORTCUTS,
  SINGLE_KEYS_STORAGE_KEY,
  type ShortcutAction,
  createShortcutReader,
  readSingleKeysOn,
  sendCandidateCommand,
  useShortcuts,
  writeSingleKeysOn,
} from "./shortcuts";

afterEach(() => {
  window.localStorage.clear();
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

const press = (key: string, extra: Partial<KeyInput> = {}): KeyInput => ({
  key,
  metaKey: false,
  ctrlKey: false,
  altKey: false,
  target: document.body,
  ...extra,
});

describe("the shortcut map", () => {
  it("has a G sequence for every page and for Help", () => {
    for (const item of GO_TARGETS) {
      expect(SHORTCUTS.find((s) => s.keys === `g ${item.goKey}`)?.description).toBe(`Go to ${item.label}`);
    }
    expect(SHORTCUTS.some((s) => s.keys === "g h")).toBe(true);
  });

  it("gives every shortcut its own keys", () => {
    const keys = SHORTCUTS.map((s) => s.keys);
    expect(new Set(keys).size).toBe(keys.length);
  });

  it("marks only the palette and Esc as always on", () => {
    expect(SHORTCUTS.filter((s) => !s.singleKey).map((s) => s.keys)).toEqual(["mod+k", "esc"]);
  });
});

describe("reading keys", () => {
  it("goes to a page when G is followed by its key inside the window", () => {
    const read = createShortcutReader();
    expect(read(press("g"), 0, true)).toBeNull();
    expect(read(press("e"), SEQUENCE_WINDOW_MS, true)).toEqual({ kind: "go", href: "/entities" });
  });

  it.each(GO_TARGETS.map((item) => [item.goKey, item.href]))("G then %s goes to %s", (key, href) => {
    const read = createShortcutReader();
    read(press("g"), 0, true);
    expect(read(press(key), 10, true)).toEqual({ kind: "go", href });
  });

  it("forgets a G after the window closes", () => {
    const read = createShortcutReader();
    read(press("g"), 0, true);
    expect(read(press("e"), SEQUENCE_WINDOW_MS + 1, true)).toBeNull();
  });

  it("forgets a G when another key comes between", () => {
    const read = createShortcutReader();
    read(press("g"), 0, true);
    read(press("x"), 10, true);
    expect(read(press("e"), 20, true)).toBeNull();
  });

  it("ignores Caps Lock and a held Shift inside a sequence", () => {
    const read = createShortcutReader();
    read(press("G"), 0, true);
    read(press("Shift"), 5, true);
    expect(read(press("E"), 10, true)).toEqual({ kind: "go", href: "/entities" });
  });

  it("reads /, [ and ?", () => {
    const read = createShortcutReader();
    expect(read(press("/"), 0, true)).toEqual({ kind: "page-search" });
    expect(read(press("["), 0, true)).toEqual({ kind: "sidebar" });
    expect(read(press("?"), 0, true)).toEqual({ kind: "shortcuts" });
  });

  it("opens the palette with Cmd+K or Ctrl+K", () => {
    const read = createShortcutReader();
    expect(read(press("k", { metaKey: true }), 0, true)).toEqual({ kind: "palette" });
    expect(read(press("k", { ctrlKey: true }), 0, true)).toEqual({ kind: "palette" });
    expect(read(press("K", { ctrlKey: true }), 0, true)).toEqual({ kind: "palette" });
    expect(read(press("k", { ctrlKey: true, altKey: true }), 0, true)).toBeNull();
  });

  it("leaves the browser's own chords alone", () => {
    const read = createShortcutReader();
    expect(read(press("g", { ctrlKey: true }), 0, true)).toBeNull();
    expect(read(press("[", { metaKey: true }), 0, true)).toBeNull();
    expect(read(press("/", { altKey: true }), 0, true)).toBeNull();
  });

  it("ignores held-down repeats", () => {
    const read = createShortcutReader();
    expect(read(press("[", { repeat: true }), 0, true)).toBeNull();
  });

  it("opens the palette once for a held Cmd+K, rather than toggling it with every repeat", () => {
    const read = createShortcutReader();
    expect(read(press("k", { metaKey: true }), 0, true)).toEqual({ kind: "palette" });
    for (const at of [30, 60, 90]) expect(read(press("k", { metaKey: true, repeat: true }), at, true)).toBeNull();
  });

  it("keeps a G pending while the G key repeats", () => {
    const read = createShortcutReader();
    read(press("g"), 0, true);
    read(press("g", { repeat: true }), 30, true);
    expect(read(press("e"), 60, true)).toEqual({ kind: "go", href: "/entities" });
  });

  it("leaves Ctrl+Shift+K to the browser", () => {
    expect(createShortcutReader()(press("K", { ctrlKey: true, shiftKey: true }), 0, true)).toBeNull();
  });
});

describe("candidate review keys", () => {
  it.each([
    ["j", "next"],
    ["k", "previous"],
    ["p", "promote"],
    ["r", "reject"],
    ["x", "select"],
  ])("%s reads as the %s command", (key, command) => {
    expect(createShortcutReader()(press(key), 0, true)).toEqual({ kind: "candidate", command });
  });

  it("reads Shift+X as a range and ignores Shift with the others", () => {
    const read = createShortcutReader();
    expect(read(press("X", { shiftKey: true }), 0, true)).toEqual({ kind: "candidate", command: "select-range" });
    expect(read(press("J", { shiftKey: true }), 10, true)).toBeNull();
  });

  it("are off with the other single-key shortcuts", () => {
    expect(createShortcutReader()(press("j"), 0, false)).toBeNull();
  });

  it.each([
    ["a field", "<input data-focus />"],
    ["a confirmation", '<div role="alertdialog"><button data-focus>Reject</button></div>'],
    ["a menu", '<div role="menu"><div role="menuitem" data-focus>Edit type</div></div>'],
  ])("never fire in %s", (_, html) => {
    document.body.innerHTML = html;
    const target = document.body.querySelector("[data-focus]");
    const read = createShortcutReader();
    for (const key of ["j", "k", "p", "r", "x"]) expect(read(press(key, { target }), 0, true)).toBeNull();
  });

  it("reach only a page with a candidate review", () => {
    expect(sendCandidateCommand("next")).toBe(false);
    document.body.innerHTML = "<div data-candidate-review></div>";
    const review = document.body.firstElementChild as HTMLElement;
    const heard: string[] = [];
    review.addEventListener(CANDIDATE_REVIEW_EVENT, (event) => heard.push((event as CustomEvent).detail));
    expect(sendCandidateCommand("promote")).toBe(true);
    expect(heard).toEqual(["promote"]);
  });
});

describe("keys that belong to the focused element", () => {
  const field = (html: string) => {
    document.body.innerHTML = html;
    return document.body.querySelector("[data-focus]") as Element;
  };

  it.each([
    ["an input", '<input data-focus />'],
    ["a textarea", "<textarea data-focus></textarea>"],
    ["a select", "<select data-focus></select>"],
    ["an editable element", '<div contenteditable="true"><p data-focus>x</p></div>'],
    ["a menu", '<div role="menu"><div role="menuitem" data-focus>Light</div></div>'],
    ["a dialog", '<div role="dialog"><button data-focus>Close</button></div>'],
  ])("never fire single-key shortcuts in %s", (_, html) => {
    const target = field(html);
    const read = createShortcutReader();
    expect(read(press("g", { target }), 0, true)).toBeNull();
    expect(read(press("e", { target }), 10, true)).toBeNull();
    expect(read(press("/", { target }), 20, true)).toBeNull();
    expect(read(press("?", { target }), 30, true)).toBeNull();
  });

  it("still let Cmd+K open the palette from a field", () => {
    const target = field("<input data-focus />");
    expect(createShortcutReader()(press("k", { metaKey: true, target }), 0, true)).toEqual({ kind: "palette" });
  });

  it("do not leave half a sequence behind: typing g in a field, then e outside, goes nowhere", () => {
    const input = field("<input data-focus />");
    const read = createShortcutReader();
    read(press("g", { target: input }), 0, true);
    expect(read(press("e"), 10, true)).toBeNull();
  });
});

describe("IME composition", () => {
  it("is never read as a shortcut", () => {
    const read = createShortcutReader();
    expect(read(press("g", { isComposing: true }), 0, true)).toBeNull();
    expect(read(press("Process", { keyCode: 229 }), 0, true)).toBeNull();
    expect(read(press("[", { keyCode: 229 }), 0, true)).toBeNull();
  });

  it("still lets Cmd+K or Ctrl+K open the palette, which is always on", () => {
    const read = createShortcutReader();
    expect(read(press("k", { metaKey: true, isComposing: true }), 0, true)).toEqual({ kind: "palette" });
    expect(read(press("k", { ctrlKey: true, isComposing: true }), 0, true)).toEqual({ kind: "palette" });
  });
});

describe("the single-key off switch", () => {
  it("defaults to on", () => {
    expect(readSingleKeysOn()).toBe(true);
  });

  it("silences single keys but not the palette", () => {
    const read = createShortcutReader();
    read(press("g"), 0, false);
    expect(read(press("e"), 10, false)).toBeNull();
    expect(read(press("?"), 20, false)).toBeNull();
    expect(read(press("k", { ctrlKey: true }), 30, false)).toEqual({ kind: "palette" });
  });

  it("survives a reload, because it lives in storage", () => {
    writeSingleKeysOn(false);
    expect(window.localStorage.getItem(SINGLE_KEYS_STORAGE_KEY)).toBe("off");
    // A reload is a fresh module state reading the same storage.
    expect(readSingleKeysOn()).toBe(false);
    writeSingleKeysOn(true);
    expect(window.localStorage.getItem(SINGLE_KEYS_STORAGE_KEY)).toBeNull();
    expect(readSingleKeysOn()).toBe(true);
  });

  it("still applies for the visit when storage is blocked", () => {
    // Safari with site data blocked throws on the property access itself.
    const original = Object.getOwnPropertyDescriptor(window, "localStorage");
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      get: () => {
        throw new Error("SecurityError");
      },
    });
    try {
      expect(readSingleKeysOn()).toBe(true);
      writeSingleKeysOn(false);
      expect(readSingleKeysOn()).toBe(false);
      writeSingleKeysOn(true);
    } finally {
      if (original) Object.defineProperty(window, "localStorage", original);
      else delete (window as { localStorage?: Storage }).localStorage;
    }
  });
});

describe("useShortcuts", () => {
  function Listener({ onAction }: { onAction: (action: ShortcutAction) => boolean | void }) {
    useShortcuts(onAction);
    return null;
  }

  it("acts on a sequence and claims the keys it used", () => {
    const onAction = vi.fn();
    render(createElement(Listener, { onAction }));
    fireEvent.keyDown(document.body, { key: "g" });
    const claimed = !fireEvent.keyDown(document.body, { key: "q" });
    expect(onAction).toHaveBeenCalledWith({ kind: "go", href: "/queries" });
    expect(claimed).toBe(true);
  });

  it("claims a held palette chord's repeats without acting on them", () => {
    const onAction = vi.fn();
    render(createElement(Listener, { onAction }));
    fireEvent.keyDown(document.body, { key: "k", ctrlKey: true });
    const claimed = !fireEvent.keyDown(document.body, { key: "k", ctrlKey: true, repeat: true });
    expect(onAction).toHaveBeenCalledOnce();
    expect(claimed).toBe(true);
  });

  it("leaves a key alone when the action did nothing with it", () => {
    render(createElement(Listener, { onAction: () => false }));
    expect(fireEvent.keyDown(document.body, { key: "/" })).toBe(true);
  });

  it("ignores single keys after they are turned off and the page reloads", () => {
    writeSingleKeysOn(false);
    const onAction = vi.fn();
    render(createElement(Listener, { onAction }));
    fireEvent.keyDown(document.body, { key: "g" });
    fireEvent.keyDown(document.body, { key: "e" });
    fireEvent.keyDown(document.body, { key: "?" });
    expect(onAction).not.toHaveBeenCalled();
    fireEvent.keyDown(document.body, { key: "k", ctrlKey: true });
    expect(onAction).toHaveBeenCalledWith({ kind: "palette" });
  });

  it("does not navigate while the user types ge into a field", () => {
    const onAction = vi.fn();
    render(createElement(Listener, { onAction }));
    const input = document.createElement("input");
    document.body.append(input);
    input.focus();
    fireEvent.keyDown(input, { key: "g" });
    fireEvent.keyDown(input, { key: "e" });
    expect(onAction).not.toHaveBeenCalled();
  });
});
