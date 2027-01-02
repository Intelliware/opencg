import {
  Bot,
  FilePenLine,
  GitBranch,
  GitMerge,
  Link2,
  Tag,
  Check,
  FolderTree,
  PencilLine,
  Keyboard,
  ListChecks,
  MessageSquareText,
  LogOut,
  Network,
  type LucideIcon,
  Monitor,
  Moon,
  PanelLeft,
  Search,
  Sun,
  Tags,
  Waypoints,
} from "lucide-react";

import { GO_TARGETS, RUN_NOW_INPUT_ID, RUN_NOW_SECTION_ID, goKeys } from "@/lib/nav";
import { dispatchPageAction } from "@/lib/page-actions";
import { shortcutKeys } from "@/lib/shortcuts";

/** What a command may do, handed to it by the palette. */
export interface CommandContext {
  pathname: string;
  push(href: string): void;
  setTheme(theme: "light" | "dark" | "system"): void;
  toggleSidebar(): void;
  openShortcuts(): void;
  signOut(): void;
}

export type CommandGroup = "Navigation" | "Actions" | "Typed";

export interface Command {
  /** Stable and unique: tests and the follow-up slices refer to commands by it. */
  id: string;
  title: string;
  group: CommandGroup;
  /** Extra words the filter matches, beyond the title. */
  keywords?: string[];
  /** In `Kbd`'s notation, from the shortcut map. */
  shortcut?: string;
  icon?: LucideIcon;
  /** Navigates here, after which the palette puts focus on the page's main. */
  href?: string;
  /** Runs once the palette has closed, so it can move focus outside it. */
  run?: (context: CommandContext) => void;
  /** Offered only with a signed-in user, which is `oidc` mode. */
  signedInOnly?: boolean;
  /** A page action: offered only on a path that matches, and never in the palette elsewhere. */
  onPath?: RegExp;
  /**
   * `run` puts focus somewhere itself: a field, another dialog, or another
   * page. Otherwise the palette hands focus back to what opened it.
   */
  movesFocus?: boolean;
}

/**
 * Already on `/ingestion`, a push to the same path neither remounts the form
 * nor fires `hashchange`, so the field is focused here. From another page the
 * form focuses itself when it mounts with the hash (design D5).
 */
function startIngestionRun({ pathname, push }: CommandContext): void {
  if (pathname === "/ingestion") {
    document.getElementById(RUN_NOW_INPUT_ID)?.focus();
    window.history.replaceState(null, "", `#${RUN_NOW_SECTION_ID}`);
  } else {
    push(`/ingestion#${RUN_NOW_SECTION_ID}`);
  }
}

const CONCEPT_PAGE_PATH = /^\/ontology\/concepts\/([^/]+)$/;
const KIND_PAGE_PATH = /^\/ontology\/kinds\/([^/]+)$/;

/**
 * A page action whose handler the page registers beside the dialog it opens
 * (`usePageAction`), so no command is offered without something to run.
 */
function pageAction(command: Omit<Command, "group" | "run" | "movesFocus"> & { opensDialog?: boolean }): Command {
  const { opensDialog = true, ...rest } = command;
  return { ...rest, group: "Actions", run: () => dispatchPageAction(command.id), movesFocus: opensDialog };
}

/**
 * The command registry: every page, and every action the shell offers. The
 * follow-up page redesigns add their pages' actions here, with their own
 * spec deltas.
 */
export const COMMANDS: Command[] = [
  ...GO_TARGETS.map(
    (item): Command => ({
      id: `go-${item.goKey}`,
      title: `Go to ${item.label}`,
      group: "Navigation",
      shortcut: goKeys(item),
      icon: item.icon,
      href: item.href,
      keywords: item.keywords,
    }),
  ),
  {
    id: "ask-question",
    title: "Ask a question",
    group: "Actions",
    keywords: ["chat", "sandbox", "answer", "model", "why"],
    icon: MessageSquareText,
    href: "/chat",
  },
  {
    id: "review-candidate-kinds",
    title: "Review candidate kinds",
    group: "Actions",
    keywords: ["ontology", "kinds", "induction", "confirm", "reject", "candidate"],
    icon: Network,
    href: "/ontology/kinds?state=candidate",
  },
  {
    id: "concept-open-in-map",
    title: "Open this concept in the map",
    group: "Actions",
    keywords: ["graph", "map", "concept", "ontology"],
    icon: Waypoints,
    onPath: CONCEPT_PAGE_PATH,
    run: ({ pathname, push }) => {
      const id = CONCEPT_PAGE_PATH.exec(pathname)?.[1];
      if (id) push(`/graph?tab=map&focus=${id}`);
    },
    movesFocus: true,
  },
  pageAction({
    id: "concept-assign-kind",
    title: "Assign kind",
    keywords: ["concept", "ontology", "kind", "class", "type"],
    icon: Tag,
    onPath: CONCEPT_PAGE_PATH,
  }),
  pageAction({
    id: "concept-edit-definition",
    title: "Edit definition",
    keywords: ["concept", "ontology", "description", "aliases", "rename"],
    icon: FilePenLine,
    onPath: CONCEPT_PAGE_PATH,
  }),
  pageAction({
    id: "concept-add-link",
    title: "Add link",
    keywords: ["concept", "ontology", "document", "resource", "iri"],
    icon: Link2,
    onPath: CONCEPT_PAGE_PATH,
  }),
  pageAction({
    id: "kind-confirm",
    title: "Confirm kind",
    keywords: ["kind", "ontology", "promote", "candidate", "review"],
    icon: Check,
    onPath: KIND_PAGE_PATH,
    opensDialog: false,
  }),
  pageAction({
    id: "kind-rename",
    title: "Rename kind",
    keywords: ["kind", "ontology", "name", "edit"],
    icon: PencilLine,
    onPath: KIND_PAGE_PATH,
  }),
  pageAction({
    id: "kind-change-parent",
    title: "Change parent",
    keywords: ["kind", "ontology", "hierarchy", "broader", "move"],
    icon: FolderTree,
    onPath: KIND_PAGE_PATH,
  }),
  pageAction({
    id: "kind-merge",
    title: "Merge kind into…",
    keywords: ["kind", "ontology", "combine", "duplicate"],
    icon: GitMerge,
    onPath: KIND_PAGE_PATH,
  }),
  {
    id: "run-agent",
    title: "Run an agent",
    group: "Actions",
    keywords: ["agent", "goal", "navigate", "plan", "steps", "sandbox"],
    icon: Bot,
    href: "/agent",
  },
  {
    id: "browse-concepts",
    title: "Browse concepts",
    group: "Actions",
    keywords: ["graph", "concept list", "knowledge graph"],
    icon: Waypoints,
    href: "/graph?tab=concepts",
  },
  {
    id: "review-candidates",
    title: "Review candidate relationships",
    group: "Actions",
    keywords: ["graph", "candidates", "promote", "reject", "suggestions"],
    icon: ListChecks,
    href: "/graph?tab=candidates",
  },
  {
    id: "manage-vocabulary",
    title: "Manage relationship types",
    group: "Actions",
    keywords: ["graph", "vocabulary", "relationship", "type"],
    icon: Tags,
    href: "/graph?tab=vocabulary",
  },
  {
    id: "start-ingestion",
    title: "Start a git ingestion run",
    movesFocus: true,
    group: "Actions",
    keywords: ["ingest", "repository", "run now", "connector"],
    icon: GitBranch,
    run: startIngestionRun,
  },
  {
    id: "theme-light",
    title: "Switch to light theme",
    group: "Actions",
    keywords: ["appearance", "mode"],
    icon: Sun,
    run: ({ setTheme }) => setTheme("light"),
  },
  {
    id: "theme-dark",
    title: "Switch to dark theme",
    group: "Actions",
    keywords: ["appearance", "mode"],
    icon: Moon,
    run: ({ setTheme }) => setTheme("dark"),
  },
  {
    id: "theme-system",
    title: "Switch to system theme",
    group: "Actions",
    keywords: ["appearance", "mode", "automatic"],
    icon: Monitor,
    run: ({ setTheme }) => setTheme("system"),
  },
  {
    id: "sidebar",
    title: "Collapse or expand sidebar",
    group: "Actions",
    keywords: ["navigation", "rail"],
    shortcut: shortcutKeys("sidebar"),
    icon: PanelLeft,
    run: ({ toggleSidebar }) => toggleSidebar(),
  },
  {
    id: "shortcuts",
    title: "Keyboard shortcuts",
    movesFocus: true,
    group: "Actions",
    keywords: ["keys", "help", "?"],
    shortcut: shortcutKeys("shortcuts"),
    icon: Keyboard,
    run: ({ openShortcuts }) => openShortcuts(),
  },
  {
    id: "sign-out",
    title: "Sign out",
    movesFocus: true,
    group: "Actions",
    keywords: ["log out", "logout"],
    icon: LogOut,
    signedInOnly: true,
    run: ({ signOut }) => signOut(),
  },
];

/**
 * The registry for the current auth mode (`none` mode has no one to sign out)
 * and page: a page action is offered only on the page it belongs to.
 */
export function commandsFor(signedIn: boolean, pathname?: string): Command[] {
  return COMMANDS.filter(
    (command) => (signedIn || !command.signedInOnly) && (!command.onPath || (pathname !== undefined && command.onPath.test(pathname))),
  );
}

/** Commands that carry the typed text to the page that can use it. */
export function handoffCommands(query: string): Command[] {
  const text = query.trim();
  if (!text) return [];
  const encoded = encodeURIComponent(text);
  return [
    {
      id: "search-vectors",
      title: `Search vectors for “${text}”`,
      group: "Typed",
      icon: Search,
      href: `/vectors?q=${encoded}`,
    },
    {
      id: "find-in-ontology",
      title: `Find in ontology “${text}”`,
      group: "Typed",
      icon: Network,
      href: `/ontology?q=${encoded}`,
    },
    {
      id: "find-concept",
      title: `Find concept “${text}”`,
      group: "Typed",
      icon: Waypoints,
      href: `/graph?tab=concepts&search=${encoded}`,
    },
  ];
}
