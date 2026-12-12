"use client";

import { PanelLeftClose, PanelLeftOpen, Search } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useId } from "react";

import { BrandMark } from "@/components/BrandMark";
import { Kbd } from "@/components/Kbd";
import { UserMenu } from "@/components/UserMenu";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { NAV_GROUPS, type NavItem, goKeys, isActivePath } from "@/lib/nav";
import { type ShellUser, shellOffset } from "@/lib/shell";
import { cn } from "@/lib/utils";

export interface SidebarProps {
  /** The signed-in user (`oidc` mode): names the user menu and offers Sign out. */
  user?: ShellUser | null;
  /** The 52 px icon rail. Ignored by the drawer, which always shows labels. */
  collapsed?: boolean;
  /** Omitted where collapsing does not apply, which hides the control. */
  onToggleCollapse?: () => void;
  onOpenPalette?: () => void;
  onOpenShortcuts?: () => void;
  /** The drawer closes itself when a link is followed. */
  onNavigate?: () => void;
  /** "drawer" is the phone sheet: in the flow, full width, never a rail. */
  variant?: "desktop" | "drawer";
}

export function Sidebar({
  user = null,
  collapsed = false,
  onToggleCollapse,
  onOpenPalette,
  onOpenShortcuts,
  onNavigate,
  variant = "desktop",
}: SidebarProps) {
  const pathname = usePathname();
  // Per instance: the drawer mounts a second sidebar while the desktop one
  // is still in the page, hidden, and fixed ids would then point the
  // drawer's lists at the hidden headings.
  const idPrefix = useId();
  const drawer = variant === "drawer";
  const rail = collapsed && !drawer;
  // A plain element so the drawer does not put a second <aside> in the page.
  const Container = drawer ? "div" : "aside";

  return (
    <Container
      className={cn(
        "flex flex-col bg-card",
        drawer ? "h-full" : "fixed inset-y-0 left-0 z-30 hidden border-r md:flex",
      )}
      style={drawer ? undefined : { width: shellOffset(collapsed) }}
    >
      <div className={cn("flex items-center gap-2 px-3 py-4", rail && "flex-col gap-3 px-2")}>
        {/* Not a link: Overview is one click below, and a seventh link would
            break the six-link promise the navigation tests hold us to. */}
        <BrandMark />
        {/* The mark's alt text is empty, so the rail keeps the name for screen readers. */}
        <span className={cn("flex-1 truncate text-base font-semibold tracking-tight", rail && "sr-only")}>openCG</span>
        {onToggleCollapse ? (
          <Hint label={rail ? "Expand sidebar" : "Collapse sidebar"} keys="[">
            <Button
              variant="ghost"
              size="icon"
              className="hidden h-8 w-8 shrink-0 md:inline-flex"
              aria-label={rail ? "Expand sidebar" : "Collapse sidebar"}
              onClick={onToggleCollapse}
            >
              {rail ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
            </Button>
          </Hint>
        ) : null}
      </div>

      <div className={cn("px-3 pb-3", rail && "px-2")}>
        <Hint label="Search or jump to…" keys="mod+k">
          <button
            type="button"
            onClick={onOpenPalette}
            className={cn(
              "flex w-full items-center gap-1.5 rounded-md border border-border bg-background py-1.5 pl-2 pr-1.5 text-xs text-fg-muted transition-colors hover:border-border-strong hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
              rail && "justify-center px-0",
            )}
          >
            <Search className="h-4 w-4 shrink-0" aria-hidden />
            <span className={cn("flex-1 truncate text-left tracking-tight", rail && "sr-only")}>Search or jump to…</span>
            {/* The tooltip already announces the keys. */}
            {rail ? null : <Kbd keys="mod+k" className="shrink-0" aria-hidden />}
          </button>
        </Hint>
      </div>

      <nav aria-label="Main" className={cn("flex-1 space-y-4 overflow-y-auto px-3 pb-3", rail && "px-2")}>
        {NAV_GROUPS.map((group) => {
          // The visible heading names the list, so the rail can hide it from
          // sight without taking the grouping away from a screen reader.
          const headingId = group.label ? `${idPrefix}-nav-${group.label.toLowerCase()}` : undefined;
          return (
            <div key={group.label ?? "primary"}>
              {group.label ? (
                <p
                  id={headingId}
                  className={cn(
                    "px-2 pb-1 text-xs font-medium uppercase tracking-wider text-fg-dimmed",
                    rail && "sr-only",
                  )}
                >
                  {group.label}
                </p>
              ) : null}
              <ul aria-labelledby={headingId} className="space-y-1">
                {group.items.map((item) => (
                  <li key={item.href}>
                    <NavLink
                      item={item}
                      active={isActivePath(pathname, item.href)}
                      rail={rail}
                      onNavigate={onNavigate}
                    />
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </nav>

      <div className={cn("border-t p-2", rail && "px-1")}>
        <UserMenu user={user} compact={rail} onOpenShortcuts={onOpenShortcuts} onNavigate={onNavigate} />
      </div>
    </Container>
  );
}

function NavLink({
  item,
  active,
  rail,
  onNavigate,
}: {
  item: NavItem;
  active: boolean;
  rail: boolean;
  onNavigate?: () => void;
}) {
  const Icon = item.icon;
  return (
    <Hint label={item.label} keys={goKeys(item)}>
      <Link
        href={item.href}
        aria-current={active ? "page" : undefined}
        onClick={onNavigate}
        className={cn(
          "flex items-center gap-3 rounded-md px-2 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
          active ? "bg-accent text-foreground" : "text-fg-muted hover:bg-accent/60 hover:text-foreground",
          rail && "justify-center px-0",
        )}
      >
        <Icon className="h-4 w-4 shrink-0" aria-hidden />
        {/* Never visually hidden from the accessible name: the rail keeps the
            page name as the link's name, and shows it in the tooltip. */}
        <span className={cn("truncate", rail && "sr-only")}>{item.label}</span>
      </Link>
    </Hint>
  );
}

/**
 * The shortcut hint, beside its control and never inside it, so a link's
 * accessible name stays exactly the page name (design D4).
 */
function Hint({ label, keys, children }: { label: string; keys: string; children: ReactNode }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="right" className="flex items-center gap-2">
        <span>{label}</span>
        <Kbd keys={keys} />
      </TooltipContent>
    </Tooltip>
  );
}
