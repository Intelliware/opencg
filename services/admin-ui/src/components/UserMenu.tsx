"use client";

import { CircleHelp, Keyboard, LogOut } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { ThemeMenu } from "@/components/ThemeMenu";
import { UserBadge, rolesText } from "@/components/UserBadge";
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

export const LOCAL_MODE_LABEL = "Local mode, not signed in";

export interface UserMenuProps {
  /** The signed-in user (`oidc` mode), or null in `none` mode. */
  user?: ShellUser | null;
  /** The 52 px rail: the avatar alone, with the name in the trigger's tooltip. */
  compact?: boolean;
  /** Opens the shortcuts dialog. Mounted by the shell from phase 4. */
  onOpenShortcuts?: () => void;
  /** Radix's own prop, so a story can show the menu itself. */
  defaultOpen?: boolean;
}

/** The sidebar footer: who you are, and everything that isn't a page. */
export function UserMenu({ user = null, compact = false, onOpenShortcuts, defaultOpen }: UserMenuProps) {
  // The whole trigger is named for the mode, because a label on the badge
  // inside it would name nothing and never reach the button (design D4).
  const label = user ? `Signed in as ${user.principal}` : LOCAL_MODE_LABEL;

  const trigger = (
    <DropdownMenuTrigger asChild>
      <button
        type="button"
        aria-label={label}
        className="flex w-full min-w-0 items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
      >
        {user ? (
          <UserBadge principal={user.principal} roles={user.roles} compact={compact} />
        ) : (
          <LocalBadge compact={compact} />
        )}
      </button>
    </DropdownMenuTrigger>
  );

  return (
    <DropdownMenu defaultOpen={defaultOpen}>
      {compact ? (
        <Tooltip>
          <TooltipTrigger asChild>{trigger}</TooltipTrigger>
          <TooltipContent side="right">{user ? `${user.principal} · ${rolesText(user.roles)}` : label}</TooltipContent>
        </Tooltip>
      ) : (
        trigger
      )}
      <DropdownMenuContent align="start" side="top" sideOffset={8} className="w-60">
        <DropdownMenuLabel className="font-normal">
          {user ? (
            <>
              <span className="block truncate text-sm font-medium">{user.principal}</span>
              <span className="block truncate text-xs text-fg-muted">{rolesText(user.roles)}</span>
            </>
          ) : (
            <span className="block text-sm font-medium">{LOCAL_MODE_LABEL}</span>
          )}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <ThemeMenu />
        <DropdownMenuSeparator />
        <DropdownMenuItem inset onSelect={() => onOpenShortcuts?.()}>
          <Keyboard className="mr-2 h-4 w-4" aria-hidden />
          Keyboard shortcuts
          <DropdownMenuShortcut>?</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuItem inset asChild>
          {/* Not prefetched: one item in a menu, rarely the one chosen. */}
          <Link href="/help" prefetch={false}>
            <CircleHelp className="mr-2 h-4 w-4" aria-hidden />
            Help and status
          </Link>
        </DropdownMenuItem>
        {user ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem inset onSelect={submitSignOut}>
              <LogOut className="mr-2 h-4 w-4" aria-hidden />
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
