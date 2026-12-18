"use client";

import Link from "next/link";
import type { MouseEvent, ReactNode } from "react";

import { useConceptPanel } from "@/lib/concept-panel";

export interface ConceptNameLinkProps {
  conceptId: string;
  children: ReactNode;
  className?: string;
}

/**
 * A concept's name on an ontology screen. A plain click opens the shared
 * concept panel (`concept=<id>`) so the list underneath keeps its scroll and
 * filters; a modified click, a middle click or a screen without the panel goes
 * to the full concept page, which is also the link's `href`.
 */
export function ConceptNameLink({ conceptId, children, className }: ConceptNameLinkProps) {
  const panel = useConceptPanel();
  function onClick(event: MouseEvent<HTMLAnchorElement>) {
    if (!panel.available || event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    panel.open(conceptId, event.currentTarget);
  }
  return (
    <Link href={`/ontology/concepts/${encodeURIComponent(conceptId)}`} onClick={onClick} className={className}>
      {children}
    </Link>
  );
}
