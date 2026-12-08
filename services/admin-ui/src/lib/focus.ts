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

/**
 * Returns focus to whatever opened a dialog. A Radix dialog only does this
 * for its own `Dialog.Trigger`, and the palette and shortcuts dialog open from
 * shortcuts, menus and the sidebar instead, so without this Esc leaves focus
 * on the page body.
 */
export function useReturnFocus() {
  const opener = useRef<HTMLElement | null>(null);

  /** For the dialog's `onOpenAutoFocus`, which runs before focus moves in. */
  const remember = useCallback(() => {
    opener.current = returnTarget(document.activeElement);
  }, []);

  /** Puts focus back; the page's content is the fallback if the opener has gone. */
  const restore = useCallback(() => {
    const target = opener.current;
    opener.current = null;
    if (target?.isConnected) target.focus();
    else document.getElementById(MAIN_ID)?.focus();
  }, []);

  return { remember, restore };
}
