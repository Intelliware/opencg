"use client";

import { ChevronDown, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import type { KindNode } from "@/lib/ontology";
import { cn } from "@/lib/utils";

export interface KindTreeProps {
  tree: readonly KindNode[];
  selectedKindId?: string | null;
  /** The "Unkinded" entry is the selected one. */
  unkindedSelected?: boolean;
  hrefFor?: (kindId: string) => string;
  className?: string;
}

const defaultHref = (kindId: string) => `/ontology?kind=${encodeURIComponent(kindId)}`;

/** The ids of every ancestor of `target`, so the selected kind starts visible. */
function ancestorsOf(tree: readonly KindNode[], target: string | null | undefined): string[] {
  if (!target) return [];
  const walk = (nodes: readonly KindNode[], path: string[]): string[] | null => {
    for (const node of nodes) {
      if (node.kind.kind_id === target) return path;
      const found = walk(node.children, [...path, node.kind.kind_id]);
      if (found) return found;
    }
    return null;
  };
  return walk(tree, []) ?? [];
}

/**
 * The kind hierarchy as nested lists of links with disclosure buttons, so a
 * screen reader gets the structure with standard keys. Candidate kinds say so
 * in text, and "Unkinded" is always the last entry.
 */
export function KindTree({ tree, selectedKindId, unkindedSelected = false, hrefFor = defaultHref, className }: KindTreeProps) {
  const [open, setOpen] = useState<Set<string>>(() => new Set(ancestorsOf(tree, selectedKindId)));
  const toggle = (id: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const renderNodes = (nodes: readonly KindNode[], depth: number) => (
    <ul className={cn("space-y-0.5", depth > 0 && "ml-4 border-l pl-1")}>
      {nodes.map((node) => {
        const id = node.kind.kind_id;
        const expanded = open.has(id);
        const hasChildren = node.children.length > 0;
        const selected = selectedKindId === id;
        return (
          <li key={id}>
            <div className="flex items-center gap-0.5">
              {hasChildren ? (
                <button
                  type="button"
                  aria-expanded={expanded}
                  aria-controls={`kind-children-${id}`}
                  aria-label={`${expanded ? "Collapse" : "Expand"} ${node.kind.name}`}
                  onClick={() => toggle(id)}
                  className="flex h-6 w-6 shrink-0 items-center justify-center rounded text-fg-muted hover:bg-accent"
                >
                  {expanded ? <ChevronDown className="h-4 w-4" aria-hidden /> : <ChevronRight className="h-4 w-4" aria-hidden />}
                </button>
              ) : (
                <span className="h-6 w-6 shrink-0" aria-hidden />
              )}
              <Link
                href={hrefFor(id)}
                aria-current={selected ? "page" : undefined}
                className={cn(
                  "min-w-0 flex-1 break-words rounded px-1.5 py-1 text-sm text-foreground no-underline hover:bg-accent/50",
                  selected && "bg-accent font-medium",
                )}
              >
                {node.kind.name}
                {node.kind.state === "candidate" ? (
                  <span className="ml-1.5 rounded border px-1 text-xs text-warning-fg">Candidate</span>
                ) : null}
              </Link>
            </div>
            {hasChildren && expanded ? <div id={`kind-children-${id}`}>{renderNodes(node.children, depth + 1)}</div> : null}
          </li>
        );
      })}
    </ul>
  );

  return (
    <nav aria-label="Kinds" className={cn("text-sm", className)}>
      {tree.length ? renderNodes(tree, 0) : <p className="px-1.5 py-1 text-fg-muted">No kinds to show</p>}
      <ul className="mt-1">
        <li>
          <Link
            href="/ontology?kind=unkinded"
            aria-current={unkindedSelected ? "page" : undefined}
            className={cn(
              "ml-6 block rounded px-1.5 py-1 text-foreground no-underline hover:bg-accent/50",
              unkindedSelected && "bg-accent font-medium",
            )}
          >
            Unkinded
          </Link>
        </li>
      </ul>
    </nav>
  );
}
