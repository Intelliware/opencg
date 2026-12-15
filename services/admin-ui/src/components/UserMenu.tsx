"use client";

import { CircleHelp, Keyboard, LogOut } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { ThemeMenu } from "@/components/ThemeMenu";
import { UserBadge, rolesAndTenantText } from "@/components/UserBadge";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { type ShellUser, submitSignOut } from "@/lib/shell";
import { cn } from "@/lib/utils";

export const LOCAL_MODE_LABEL = "Local mode, not signed in";

export interface UserMenuProps {
  /** The signed-in user (`oidc` mode), or null in `none` mode. */
  user?: ShellUser | null;
  /** The 52 px rail: the avatar alone, with the name in the trigger's tooltip. */
  compact?: boolean;
  /** Opens the shortcuts dialog. Mounted by the shell from phase 4. */
  onOpenShortcuts?: () => void;
  /** Called when a menu item leaves the page, so the phone drawer can close. */
  onNavigate?: () => void;
  /** Radix's own prop, so a story can show the menu itself. */
  defaultOpen?: boolean;
}

/** The sidebar footer: who you are, and everything that isn't a page. */
export function UserMenu({ user = null, compact = false, onOpenShortcuts, onNavigate, defaultOpen }: UserMenuProps) {
  // The trigger is named for the mode. It is an empty button laid over the
  // badge rather than wrapped around it: a name has to contain the visible
  // text inside its control (WCAG 2.5.3), and "Signed in as alice" cannot
  // contain the avatar letter or the roles. Beside the button, they are what
  // the button sits on rather than part of its label.
  const label = user ? `Signed in as ${user.principal}` : LOCAL_MODE_LABEL;

  const trigger = (
    <DropdownMenuTrigger asChild>
      <button
        type="button"
        aria-label={label}
        className="absolute inset-0 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
      />
    </DropdownMenuTrigger>
  );

  return (
    // Not modal: a modal menu hides the rest of the page with aria-hidden while
    // its trigger stays focusable (axe aria-hidden-focus). Esc and an outside
    // click still close it; Radix keeps Tab inside a menu, modal or not.
    <DropdownMenu modal={false} defaultOpen={defaultOpen}>
      <div
        className={cn(
          "relative flex min-w-0 items-center rounded-md px-2 py-1.5 transition-colors has-[button:hover]:bg-accent has-[button[data-state=open]]:bg-accent",
          // The rail's footer is 43 px inside: padding would push the avatar off-centre.
          compact && "justify-center px-0",
        )}
      >
        {user ? (
          <UserBadge principal={user.principal} roles={user.roles} tenant={user.tenant} compact={compact} />
        ) : (
          <LocalBadge compact={compact} />
        )}
        {compact ? (
          <Tooltip>
            <TooltipTrigger asChild>{trigger}</TooltipTrigger>
            <TooltipContent side="right">{user ? `${user.principal} · ${rolesAndTenantText(user.roles, user.tenant)}` : label}</TooltipContent>
          </Tooltip>
        ) : (
          trigger
        )}
      </div>
      <DropdownMenuContent align="start" side="top" sideOffset={8} className="w-60">
        <DropdownMenuLabel className="font-normal">
          {user ? (
            <>
              <span className="block truncate text-sm font-medium">{user.principal}</span>
              <span className="block truncate text-xs text-fg-muted">{rolesAndTenantText(user.roles, user.tenant)}</span>
            </>
          ) : (
            <span className="block text-sm font-medium">{LOCAL_MODE_LABEL}</span>
          )}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <ThemeMenu />
        <DropdownMenuSeparator />
        <DropdownMenuItem inset onSelect={() => onOpenShortcuts?.()}>
          <Keyboard className="h-4 w-4" aria-hidden />
          Keyboard shortcuts
          <DropdownMenuShortcut>?</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuItem inset asChild>
          {/* Not prefetched: one item in a menu, rarely the one chosen. */}
          <Link href="/help" prefetch={false} onClick={onNavigate}>
            <CircleHelp className="h-4 w-4" aria-hidden />
            Help and status
          </Link>
        </DropdownMenuItem>
        {user ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem inset onSelect={submitSignOut}>
              <LogOut className="h-4 w-4" aria-hidden />
              Sign out
            </DropdownMenuItem>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function LocalBadge({ compact }: { compact: boolean }): ReactNode {
  return (
    <span className="flex min-w-0 items-center gap-2">
      <span
        aria-hidden
        className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-secondary text-xs font-semibold text-fg-muted"
      >
        L
      </span>
      {compact ? null : <span className="truncate text-xs font-medium text-fg-muted">Local mode</span>}
    </span>
  );
}
