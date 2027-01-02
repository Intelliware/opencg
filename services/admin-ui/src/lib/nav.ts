import {
  Bot,
  CircleHelp,
  Database,
  GitBranch,
  MessageSquareText,
  LayoutDashboard,
  Network,
  type LucideIcon,
  Plug,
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
  /** Extra words the command palette matches. */
  keywords?: string[];
}

export interface NavGroup {
  /** The group's heading, or null for the ungrouped first item. */
  label: string | null;
  items: NavItem[];
}

/**
 * The ten pages, in the order the spec fixes, grouped for the sidebar. This is
 * the one place they are listed: the shortcut map and the command palette read
 * it too, so a new page cannot reach one of the three and miss the others.
 */
export const NAV_GROUPS: NavGroup[] = [
  { label: null, items: [{ href: "/", label: "Overview", icon: LayoutDashboard, goKey: "o" }] },
  {
    label: "Explore",
    items: [
      { href: "/graph", label: "Graph", icon: Waypoints, goKey: "g" },
      {
        href: "/ontology",
        label: "Ontology",
        icon: Network,
        // "K" for kinds: `G O` is Overview.
        goKey: "k",
        keywords: ["kinds", "vocabulary", "concepts", "lineage", "taxonomy"],
      },
      { href: "/vectors", label: "Vectors", icon: Search, goKey: "v" },
      { href: "/entities", label: "Entities", icon: Database, goKey: "e" },
    ],
  },
  {
    label: "Operate",
    items: [
      { href: "/queries", label: "Queries", icon: ScrollText, goKey: "q" },
      { href: "/ingestion", label: "Ingestion", icon: GitBranch, goKey: "i" },
      {
        href: "/connect",
        label: "Connect",
        icon: Plug,
        goKey: "c",
        keywords: ["mcp", "ai tool", "claude", "chatgpt", "vs code", "cursor", "install"],
      },
    ],
  },
  {
    label: "Test",
    items: [
      {
        href: "/chat",
        label: "Chat",
        icon: MessageSquareText,
        goKey: "t",
        keywords: ["ask a question", "chat", "ask", "sandbox", "answer", "model"],
      },
      {
        href: "/agent",
        label: "Agent",
        icon: Bot,
        goKey: "a",
        keywords: ["agent", "goal", "run", "navigate", "plan", "sandbox"],
      },
    ],
  },
];

export const NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((group) => group.items);

/**
 * Help is reachable by `G H` and from the palette, but it is not a sidebar
 * link: the sidebar holds exactly the ten pages.
 */
export const HELP_ITEM: NavItem = { href: "/help", label: "Help and status", icon: CircleHelp, goKey: "h" };

/** Everywhere a `G` chord can go. */
export const GO_TARGETS: NavItem[] = [...NAV_ITEMS, HELP_ITEM];

/**
 * The Run-now form on `/ingestion`: the palette's "Start a git ingestion run"
 * lands on the section and focuses the field.
 */
export const RUN_NOW_SECTION_ID = "run-now";
export const RUN_NOW_INPUT_ID = "run-now-repo-url";

/** The chord that goes to a page, in `Kbd`'s notation. */
export const goKeys = (item: NavItem): string => `g ${item.goKey}`;

export function isActivePath(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** The full concept page's path for an ID: the concept panel's "Open full page". */
export const CONCEPT_PAGE: ((conceptId: string) => string) | null = (conceptId) =>
  `/ontology/concepts/${encodeURIComponent(conceptId)}`;
