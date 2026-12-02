import {
  Database,
  GitBranch,
  LayoutDashboard,
  type LucideIcon,
  ScrollText,
  Search,
  Waypoints,
} from "lucide-react";

export interface NavItem {
  href: string;
  /** Also the link's accessible name, so it must stay exactly this (design D4). */
  label: string;
  icon: LucideIcon;
  /** The second key of the `G` chord that goes here (design D6). */
  goKey: string;
}

export interface NavGroup {
  /** The group's heading, or null for the ungrouped first item. */
  label: string | null;
  items: NavItem[];
}

/**
 * The six pages, in the order the spec fixes, grouped for the sidebar. This is
 * the one place they are listed: the shortcut map and the command palette read
 * it too, so a new page cannot reach one of the three and miss the others.
 */
export const NAV_GROUPS: NavGroup[] = [
  { label: null, items: [{ href: "/", label: "Overview", icon: LayoutDashboard, goKey: "o" }] },
  {
    label: "Explore",
    items: [
      { href: "/graph", label: "Graph", icon: Waypoints, goKey: "g" },
      { href: "/vectors", label: "Vectors", icon: Search, goKey: "v" },
      { href: "/entities", label: "Entities", icon: Database, goKey: "e" },
    ],
  },
  {
    label: "Operate",
    items: [
      { href: "/queries", label: "Queries", icon: ScrollText, goKey: "q" },
      { href: "/ingestion", label: "Ingestion", icon: GitBranch, goKey: "i" },
    ],
  },
];

export const NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((group) => group.items);

/** The shortcut hint shown beside a page, as a tooltip or a palette hint. */
export const goHint = (item: NavItem): string => `G ${item.goKey.toUpperCase()}`;

export function isActivePath(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}
