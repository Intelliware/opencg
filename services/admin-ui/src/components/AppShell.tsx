"use client";

import { Menu, Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { type CSSProperties, type MouseEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { BrandMark } from "@/components/BrandMark";
import { CommandPalette } from "@/components/CommandPalette";
import { ModeBanner } from "@/components/ModeBanner";
import { ShortcutsDialog } from "@/components/ShortcutsDialog";
import { Sidebar } from "@/components/Sidebar";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { TooltipProvider } from "@/components/ui/tooltip";
import { handOverFocus } from "@/lib/focus";
import { markPlatform } from "@/lib/platform";
import { MAIN_ID, SIGNOUT_FORM_ID, type ShellUser, shellOffset, writeCollapsedCookie } from "@/lib/shell";
import { ShellContext } from "@/lib/shell-context";
import { type ShortcutAction, sendCandidateCommand, useShortcuts } from "@/lib/shortcuts";

const DESKTOP = "(min-width: 768px)";

/**
 * `/` focuses the page's own search field, marked `data-page-search`. Where a
 * page has none, the key is left to the browser.
 */
function focusPageSearch(): boolean {
  const field = [...document.querySelectorAll<HTMLElement>("[data-page-search]")].find(
    (element) => element.getClientRects().length > 0,
  );
  if (!field) return false;
  field.focus();
  if (field instanceof HTMLInputElement) field.select();
  return true;
}

export interface AppShellProps {
  children: ReactNode;
  /** The signed-in user (`oidc` mode), or null in `none` mode. */
  user?: ShellUser | null;
  /** `none` mode: shows the mode banner and offers no sign-out. */
  open?: boolean;
  /** From the `opencg_sidebar` cookie, which the server layout reads. */
  initialCollapsed?: boolean;
}

/**
 * The frame every route renders inside. It is a client component because the
 * sidebar's width and the content's offset move together, and the root layout
 * is a server component that cannot react to a click (design D4).
 *
 * It also owns the keyboard: the one shortcut listener, the command palette
 * and the shortcuts dialog live here, so every route has them.
 */
export function AppShell({ children, user = null, open = false, initialCollapsed = false }: AppShellProps) {
  const router = useRouter();
  const [collapsed, setCollapsed] = useState(initialCollapsed);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  // The cookie is written here, not in a state updater: React may call an
  // updater twice to check it is pure.
  const toggleCollapsed = useCallback(() => {
    const next = !collapsed;
    writeCollapsedCookie(next);
    setCollapsed(next);
  }, [collapsed]);

  const menuButton = useRef<HTMLButtonElement>(null);

  // A server error with no Suspense boundary below it makes React render the
  // whole document in the browser, where the head's inline platform script
  // does not run again. Every route has a boundary; this keeps the key labels
  // right if one ever does not.
  useEffect(() => {
    if (!document.documentElement.hasAttribute("data-platform")) markPlatform();
  }, []);

  // Opened from the phone drawer, which closes as they open: focus goes back
  // to the drawer's menu button, not to a control inside the drawer.
  const openPalette = useCallback(() => {
    if (drawerOpen) handOverFocus(menuButton.current);
    setDrawerOpen(false);
    setShortcutsOpen(false);
    setPaletteOpen(true);
  }, [drawerOpen]);

  const openShortcuts = useCallback(() => {
    if (drawerOpen) handOverFocus(menuButton.current);
    setDrawerOpen(false);
    setShortcutsOpen(true);
  }, [drawerOpen]);

  const shellActions = useMemo(() => ({ openPalette, openShortcuts }), [openPalette, openShortcuts]);

  useShortcuts((action: ShortcutAction) => {
    switch (action.kind) {
      case "palette":
        if (paletteOpen) setPaletteOpen(false);
        else openPalette();
        return;
      case "go":
        router.push(action.href);
        return;
      case "page-search":
        return focusPageSearch();
      case "sidebar":
        // There is no rail below 768 px: the sidebar is the drawer there.
        if (!window.matchMedia(DESKTOP).matches) return false;
        toggleCollapsed();
        return;
      case "shortcuts":
        openShortcuts();
        return;
      case "candidate":
        return sendCandidateCommand(action.command);
    }
  });

  // Done here rather than left to the browser: a fragment link moves focus in
  // Chrome but not everywhere, and preventing the default keeps #main out of
  // the history as well.
  const skipToContent = useCallback((event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    const main = document.getElementById(MAIN_ID);
    main?.focus();
    main?.scrollIntoView();
  }, []);

  return (
    <TooltipProvider delayDuration={300}>
      <a
        href={`#${MAIN_ID}`}
        onClick={skipToContent}
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:border focus:bg-popover focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-popover-foreground focus:shadow-2 focus:outline-none focus:ring-2 focus:ring-ring"
      >
        Skip to content
      </a>

      <Sidebar
        user={user}
        collapsed={collapsed}
        onToggleCollapse={toggleCollapsed}
        onOpenPalette={openPalette}
        onOpenShortcuts={openShortcuts}
      />

      <div className="sticky top-0 z-20 flex h-12 items-center gap-2 border-b bg-card px-2 md:hidden">
        <Sheet open={drawerOpen} onOpenChange={setDrawerOpen}>
          <SheetTrigger asChild>
            <Button ref={menuButton} variant="ghost" size="icon" aria-label="Open navigation">
              <Menu className="h-5 w-5" />
            </Button>
          </SheetTrigger>
          <SheetContent side="left" className="w-64 p-0">
            {/* The drawer is always named and always shows labels, whatever the
                collapse cookie says: there is no rail below 768 px. */}
            <SheetTitle className="sr-only">Navigation</SheetTitle>
            <SheetDescription className="sr-only">The admin UI&rsquo;s six pages, and your account.</SheetDescription>
            <Sidebar
              variant="drawer"
              user={user}
              onNavigate={() => setDrawerOpen(false)}
              onOpenPalette={openPalette}
              onOpenShortcuts={openShortcuts}
            />
          </SheetContent>
        </Sheet>
        <BrandMark size={24} />
        <span className="flex-1 truncate text-sm font-semibold tracking-tight">openCG</span>
        <Button variant="ghost" size="icon" aria-label="Search or jump to…" onClick={openPalette}>
          <Search className="h-5 w-5" />
        </Button>
      </div>

      <main
        id={MAIN_ID}
        tabIndex={-1}
        style={{ "--shell-offset": shellOffset(collapsed) } as CSSProperties}
        className="mx-auto min-w-0 max-w-7xl px-4 py-6 focus:outline-none md:ml-[var(--shell-offset)] md:px-6"
      >
        {open ? <ModeBanner /> : null}
        <ShellContext.Provider value={shellActions}>{children}</ShellContext.Provider>
      </main>

      <CommandPalette
        open={paletteOpen}
        onOpenChange={setPaletteOpen}
        signedIn={Boolean(user)}
        onToggleSidebar={toggleCollapsed}
        onOpenShortcuts={openShortcuts}
      />
      <ShortcutsDialog open={shortcutsOpen} onOpenChange={setShortcutsOpen} />

      {/* One form for the user menu and the palette: the
          sign-out route answers with a cross-origin redirect to the IdP that
          only a real form post can follow (design D4). */}
      {user ? <form id={SIGNOUT_FORM_ID} method="post" action="/api/auth/signout" className="hidden" /> : null}
    </TooltipProvider>
  );
}
