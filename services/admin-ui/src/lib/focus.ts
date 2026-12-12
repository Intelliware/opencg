import { useCallback, useRef } from "react";

import { MAIN_ID } from "@/lib/shell";

/**
 * Where focus should go back to when an overlay opened from `active` closes.
 * A menu item is gone by then, so its menu's trigger stands in for it: Radix
 * labels a menu with the id of the button that opened it.
 */
export function returnTarget(active: Element | null): HTMLElement | null {
  if (!(active instanceof HTMLElement) || active === document.body) return null;
  const menu = active.closest('[role="menu"]');
  if (!menu) return active;
  const triggerId = menu.getAttribute("aria-labelledby");
  return triggerId ? document.getElementById(triggerId) : null;
}

/** Each open dialog's opener, so a dialog opened over it can take it on. */
const openers = new WeakMap<Element, HTMLElement | null>();

/**
 * The opener of another of these dialogs that `active` sits in. That dialog
 * is closing: the shell closes one overlay as it opens the next, so the
 * palette opened from the shortcuts dialog should hand focus back to what
 * opened that, not to a control that is about to disappear. Undefined when
 * `active` is not in one.
 */
function inheritedTarget(active: Element | null, container: Element): HTMLElement | null | undefined {
  const dialog = active?.closest('[role="dialog"]');
  if (!dialog || dialog === container || !openers.has(dialog)) return undefined;
  return openers.get(dialog) ?? null;
}

let handedOver: HTMLElement | null = null;

/**
 * Names where the next dialog to open should return focus, for an opener this
 * module cannot see. The phone drawer is a Radix sheet whose trigger stops
 * naming it as soon as it starts to close, so the shell hands its menu button
 * over when it opens the palette or the shortcuts dialog from the drawer.
 */
export function handOverFocus(target: HTMLElement | null): void {
  handedOver = target;
}

/**
 * Returns focus to whatever opened a dialog. A Radix dialog only does this
 * for its own `Dialog.Trigger`, and the palette and shortcuts dialog open from
 * shortcuts, menus and the sidebar instead, so without this Esc leaves focus
 * on the page body.
 */
export function useReturnFocus() {
  const self = useRef<Element | null>(null);

  /** For the dialog's `onOpenAutoFocus`, which runs before focus moves in. */
  const remember = useCallback((event: Event) => {
    const container = event.currentTarget as Element;
    self.current = container;
    const active = document.activeElement;
    const inherited = handedOver ?? inheritedTarget(active, container);
    handedOver = null;
    openers.set(container, inherited === undefined ? returnTarget(active) : inherited);
  }, []);

  /** Puts focus back; the page's content is the fallback if the opener has gone. */
  const restore = useCallback(() => {
    const container = self.current;
    self.current = null;
    const target = container ? (openers.get(container) ?? null) : null;
    const next = document.querySelector('[role="dialog"][data-state="open"]');
    if (next) {
      // Another overlay opened as this one closed: focus is its to manage. If
      // this one was already gone when it opened (no exit animation), it found
      // nothing to inherit, so hand it this opener now.
      if (target && !openers.get(next)) openers.set(next, target);
      return;
    }
    if (target?.isConnected) target.focus();
    else document.getElementById(MAIN_ID)?.focus();
  }, []);

  /**
   * Instead of `restore`, for a dialog that closes to open another: the next
   * one returns focus to this one's opener. The palette is gone, focus on the
   * body, by the time the shortcuts dialog it opens looks for an opener.
   */
  const handOver = useCallback(() => {
    const container = self.current;
    self.current = null;
    handOverFocus(container ? (openers.get(container) ?? null) : null);
  }, []);

  return { remember, restore, handOver };
}
