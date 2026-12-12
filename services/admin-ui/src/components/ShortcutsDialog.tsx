"use client";

import { useId } from "react";

import { Kbd } from "@/components/Kbd";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useReturnFocus } from "@/lib/focus";
import { SHORTCUTS, type Shortcut, useSingleKeysOn, writeSingleKeysOn } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";

export interface ShortcutsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** Every shortcut in the map, and the switch that turns the single-key ones off. */
export function ShortcutsDialog({ open, onOpenChange }: ShortcutsDialogProps) {
  // It opens from `?`, the user menu and the palette, none of them a
  // Dialog.Trigger, so it hands focus back itself.
  const { remember, restore } = useReturnFocus();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        // Scrolls inside itself on a landscape phone or at high zoom, so the
        // switch and Close stay reachable.
        className="max-h-[calc(100dvh-2rem)] max-w-md gap-5 overflow-y-auto overscroll-contain"
        onOpenAutoFocus={(event) => {
          remember(event);
          // The dialog itself, not its first control: that is the switch, and
          // a Space pressed straight after `?` would turn shortcuts off.
          event.preventDefault();
          (event.currentTarget as HTMLElement).focus();
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          restore();
        }}
      >
        <DialogHeader>
          <DialogTitle>Keyboard shortcuts</DialogTitle>
          <DialogDescription>Work anywhere in the admin UI except while you type in a field.</DialogDescription>
        </DialogHeader>
        <ShortcutList />
        <SingleKeyToggle />
      </DialogContent>
    </Dialog>
  );
}

const GROUPS: Shortcut["group"][] = ["Navigation", "General"];

/** The shortcut map as a list, grouped. The help page shows the same list. */
export function ShortcutList({ className }: { className?: string }) {
  const singleKeysOn = useSingleKeysOn();
  return (
    <div className={cn("space-y-4", className)}>
      {GROUPS.map((group) => (
        <section key={group}>
          <h3 className="pb-1 text-xs font-medium uppercase tracking-wider text-fg-dimmed">{group}</h3>
          <dl className="divide-y">
            {SHORTCUTS.filter((shortcut) => shortcut.group === group).map((shortcut) => {
              const off = shortcut.singleKey && !singleKeysOn;
              return (
                <div key={shortcut.id} className="flex items-center justify-between gap-4 py-1.5 text-sm">
                  <dt className={cn(off && "text-fg-dimmed")}>
                    {shortcut.description}
                    {off ? <span className="sr-only"> (turned off)</span> : null}
                  </dt>
                  {/* Dimmed with a tested token, not opacity, so the caps keep 4.5:1. */}
                  <dd className={cn("shrink-0", off && "[&_kbd]:bg-transparent [&_kbd]:text-fg-dimmed")}>
                    <Kbd keys={shortcut.keys} />
                  </dd>
                </div>
              );
            })}
          </dl>
        </section>
      ))}
    </div>
  );
}

/**
 * Turns the character-key shortcuts off for speech-input and screen-reader
 * users (WCAG 2.2, 2.1.4). The palette chord and Esc keep working. The
 * setting is read only in the browser, so the server always renders it on.
 */
export function SingleKeyToggle() {
  const on = useSingleKeysOn();
  const hintId = useId();
  return (
    <div className="flex items-start justify-between gap-4 rounded-md border bg-surface-panel p-3">
      <div className="text-sm">
        <label htmlFor={`${hintId}-switch`} className="font-medium">
          Single-key shortcuts
        </label>
        <p id={hintId} className="pt-0.5 text-xs text-fg-muted">
          Turn these off if you use speech input or your screen reader&rsquo;s own single-key commands.{" "}
          <Kbd keys="mod+k" /> and <Kbd keys="esc" /> keep working.
        </p>
      </div>
      <span className="relative mt-0.5 inline-flex shrink-0">
        <input
          id={`${hintId}-switch`}
          type="checkbox"
          role="switch"
          checked={on}
          aria-describedby={hintId}
          onChange={(event) => writeSingleKeysOn(event.target.checked)}
          className="peer absolute inset-0 z-10 cursor-pointer opacity-0"
        />
        <span
          aria-hidden
          className="h-6 w-11 rounded-full border border-border-strong bg-muted transition-colors peer-checked:border-brand peer-checked:bg-brand peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-background"
        />
        <span
          aria-hidden
          className="pointer-events-none absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-fg-muted shadow-1 transition-transform peer-checked:translate-x-5 peer-checked:bg-fg-on-brand"
        />
      </span>
    </div>
  );
}
