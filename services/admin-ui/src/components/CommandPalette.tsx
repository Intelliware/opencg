"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { Command as Cmdk, defaultFilter } from "cmdk";
import { Search, X } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { useMemo, useRef, useState } from "react";

import { Kbd } from "@/components/Kbd";
import { DialogOverlay, DialogPortal } from "@/components/ui/dialog";
import { type Command, type CommandContext, type CommandGroup, commandsFor, handoffCommands } from "@/lib/commands";
import { useReturnFocus } from "@/lib/focus";
import { MAIN_ID, submitSignOut } from "@/lib/shell";
import { cn } from "@/lib/utils";

export interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** A signed-in user (`oidc` mode) also gets Sign out. */
  signedIn: boolean;
  onToggleSidebar: () => void;
  onOpenShortcuts: () => void;
  /** Starts the palette with text typed, for stories. */
  defaultQuery?: string;
}

/**
 * The command palette: cmdk inside our Radix dialog (design D5). Its contents
 * mount only while it is open, and its items navigate with `router.push()`
 * rather than links, so opening and filtering it makes no request at all.
 */
export function CommandPalette({
  open,
  onOpenChange,
  signedIn,
  onToggleSidebar,
  onOpenShortcuts,
  defaultQuery = "",
}: CommandPaletteProps) {
  const router = useRouter();
  const pathname = usePathname();
  const { setTheme } = useTheme();
  const { remember, restore, handOver } = useReturnFocus();
  // What to do once the dialog has closed, set only when a command ran. Esc
  // and outside clicks instead return focus to what opened the palette.
  const afterClose = useRef<(() => void) | null>(null);

  const run = (command: Command) => {
    if (command.href) {
      router.push(command.href);
      afterClose.current = () => document.getElementById(MAIN_ID)?.focus();
    } else if (command.run) {
      const context: CommandContext = {
        pathname,
        push: (href) => router.push(href),
        setTheme,
        toggleSidebar: onToggleSidebar,
        openShortcuts: () => {
          handOver();
          onOpenShortcuts();
        },
        signOut: submitSignOut,
      };
      // Deferred until the focus trap is gone, or a command that focuses
      // something outside the palette would have its focus pulled back. One
      // that does not, such as a theme switch, returns focus to the opener.
      const action = command.run;
      const movesFocus = command.movesFocus;
      afterClose.current = () => {
        action(context);
        if (!movesFocus) restore();
      };
    }
    onOpenChange(false);
  };

  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPortal>
        <DialogOverlay />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          onOpenAutoFocus={remember}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            const next = afterClose.current;
            afterClose.current = null;
            if (next) next();
            else restore();
          }}
          className="fixed left-1/2 top-[12vh] z-50 w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 overflow-hidden rounded-lg border bg-popover text-popover-foreground shadow-3 duration-base data-[state=closed]:animate-out data-[state=open]:animate-in data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95"
        >
          <DialogPrimitive.Title className="sr-only">Command palette</DialogPrimitive.Title>
          <PaletteBody signedIn={signedIn} defaultQuery={defaultQuery} onRun={run} />
        </DialogPrimitive.Content>
      </DialogPortal>
    </DialogPrimitive.Root>
  );
}

const GROUP_ORDER: CommandGroup[] = ["Navigation", "Actions"];

interface Section {
  /** Stable across keystrokes, unlike the hand-off heading, which shows the text. */
  id: string;
  heading: string;
  commands: Command[];
}

/**
 * Orders what to show for the typed text. cmdk's own filter is off so the
 * order is ours: matching commands first, best match first, and the hand-offs
 * after them. Typing `ent` then makes "Go to Entities" the active result,
 * while text that matches no command leaves the hand-offs at the top.
 */
export function paletteSections(query: string, signedIn: boolean, pathname?: string): Section[] {
  const commands = commandsFor(signedIn, pathname);
  const text = query.trim();
  if (!text) {
    return GROUP_ORDER.map((group) => ({ id: group, heading: group, commands: commands.filter((c) => c.group === group) }));
  }
  const scored = commands
    .map((command) => ({ command, score: defaultFilter(command.title, text, command.keywords) }))
    .filter(({ score }) => score > 0);
  const sections = GROUP_ORDER.map((group) => {
    const matches = scored.filter(({ command }) => command.group === group).sort((a, b) => b.score - a.score);
    return { id: group, heading: group, best: matches[0]?.score ?? 0, commands: matches.map(({ command }) => command) };
  })
    .filter((section) => section.commands.length > 0)
    .sort((a, b) => b.best - a.best)
    .map(({ id, heading, commands }) => ({ id, heading, commands }));
  return [...sections, { id: "Typed", heading: `With “${text}”`, commands: handoffCommands(text) }];
}

function PaletteBody({
  signedIn,
  defaultQuery,
  onRun,
}: {
  signedIn: boolean;
  defaultQuery: string;
  onRun: (command: Command) => void;
}) {
  const pathname = usePathname();
  // Lives inside the dialog's content, so every opening starts empty.
  const [query, setQuery] = useState(defaultQuery);
  const sections = useMemo(() => paletteSections(query, signedIn, pathname), [query, signedIn, pathname]);

  return (
    // No vim bindings: Ctrl+K is the palette's own toggle, not "move up".
    <Cmdk label="Command palette" shouldFilter={false} loop vimBindings={false} className="flex flex-col">
      <div className="flex items-center gap-2 border-b px-3">
        <Search className="h-4 w-4 shrink-0 text-fg-muted" aria-hidden />
        <Cmdk.Input
          value={query}
          onValueChange={setQuery}
          placeholder="Search or jump to…"
          className="h-12 flex-1 bg-transparent text-sm outline-none placeholder:text-fg-muted"
        />
        {/* The only way out on a touch screen, where there is no Esc key. */}
        <DialogPrimitive.Close className="-mr-1 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-sm text-fg-muted hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <X className="h-4 w-4" aria-hidden />
          <span className="sr-only">Close</span>
        </DialogPrimitive.Close>
      </div>
      <Cmdk.List className="max-h-[min(24rem,60vh)] overflow-y-auto overscroll-contain p-1">
        {sections.map((section) => (
          <Cmdk.Group
            key={section.id}
            heading={section.heading}
            className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-fg-dimmed"
          >
            {section.commands.map((command) => (
              <PaletteItem key={command.id} command={command} onRun={onRun} />
            ))}
          </Cmdk.Group>
        ))}
      </Cmdk.List>
      <p aria-hidden className="flex items-center gap-3 border-t px-3 py-2 text-xs text-fg-muted">
        <span className="inline-flex items-center gap-1">
          <Kbd keys="up down" /> to move
        </span>
        <span className="inline-flex items-center gap-1">
          <Kbd keys="enter" /> to run
        </span>
        <span className="inline-flex items-center gap-1">
          <Kbd keys="esc" /> to close
        </span>
      </p>
    </Cmdk>
  );
}

function PaletteItem({ command, onRun }: { command: Command; onRun: (command: Command) => void }) {
  const Icon = command.icon;
  return (
    <Cmdk.Item
      value={command.id}
      onSelect={() => onRun(command)}
      className={cn(
        "flex cursor-pointer items-center gap-2 rounded-md px-2 py-2 text-sm",
        // The hover surface alone is about 1.1:1 on the palette, so the active
        // result also carries the --ring colour: focus stays in the field, and
        // this is the only sign of which command Enter will run.
        "data-[selected=true]:bg-accent data-[selected=true]:text-foreground data-[selected=true]:ring-2 data-[selected=true]:ring-inset data-[selected=true]:ring-ring",
      )}
    >
      {Icon ? <Icon className="h-4 w-4 shrink-0 text-fg-muted" aria-hidden /> : null}
      <span className="flex-1 truncate">{command.title}</span>
      {/* The keys are a hint for sighted users; the item's name is its title. */}
      {command.shortcut ? <Kbd keys={command.shortcut} aria-hidden /> : null}
    </Cmdk.Item>
  );
}
