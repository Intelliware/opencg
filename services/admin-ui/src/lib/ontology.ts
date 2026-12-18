// Pure helpers for the ontology screens: the kind trail and tree, search
// grouping and lineage grouping. They work only on rows the API returned, so
// nothing here can reveal a hidden kind, concept or lineage row.

import type { ConceptKind, ConceptListItem, EdgeState, KindOrigin, LineageInput, LineageRow, Neighbour, RelationshipEdge } from "@opencg/shared";

/** Kinds that can be shown: tombstoned ones aren't listed. */
function listed(kinds: readonly ConceptKind[]): ConceptKind[] {
  return kinds.filter((k) => k.state !== "tombstoned" && !k.tombstoned_at);
}

/**
 * The kind, then each parent up to a top-level kind, returned top first. It
 * stops at a parent that isn't in the list (hidden or tombstoned), so that kind
 * reads as top-level, and at a kind it has already met, so a parent cycle ends.
 */
export function kindTrail(kinds: readonly ConceptKind[], kindId: string | null | undefined): ConceptKind[] {
  const byId = new Map(listed(kinds).map((k) => [k.kind_id, k]));
  const trail: ConceptKind[] = [];
  const seen = new Set<string>();
  let cursor = kindId ? byId.get(kindId) : undefined;
  while (cursor && !seen.has(cursor.kind_id)) {
    seen.add(cursor.kind_id);
    trail.unshift(cursor);
    cursor = cursor.parent_kind_id ? byId.get(cursor.parent_kind_id) : undefined;
  }
  return trail;
}

export interface KindNode {
  kind: ConceptKind;
  children: KindNode[];
}

function byName(a: ConceptKind, b: ConceptKind): number {
  return a.name.localeCompare(b.name);
}

/**
 * Kinds nested under their visible parent. A kind whose parent is hidden or
 * missing is top-level, and a parent cycle is broken at its first kind in name
 * order so every listed kind appears exactly once.
 */
export function kindTree(kinds: readonly ConceptKind[]): KindNode[] {
  const all = listed(kinds).sort(byName);
  const ids = new Set(all.map((k) => k.kind_id));
  const children = new Map<string, ConceptKind[]>();
  const roots: ConceptKind[] = [];
  for (const kind of all) {
    const parent = kind.parent_kind_id;
    if (parent && parent !== kind.kind_id && ids.has(parent)) {
      children.set(parent, [...(children.get(parent) ?? []), kind]);
    } else {
      roots.push(kind);
    }
  }
  const placed = new Set<string>();
  const build = (kind: ConceptKind): KindNode => {
    placed.add(kind.kind_id);
    return {
      kind,
      children: (children.get(kind.kind_id) ?? []).filter((c) => !placed.has(c.kind_id)).map(build),
    };
  };
  const tree = roots.map(build);
  // Kinds left over sit in a cycle with no top-level entry: surface each once.
  for (const kind of all) {
    if (!placed.has(kind.kind_id)) tree.push(build(kind));
  }
  return tree;
}

/** The tree flattened in display order. */
export function flattenKindTree(tree: readonly KindNode[]): ConceptKind[] {
  return tree.flatMap((node) => [node.kind, ...flattenKindTree(node.children)]);
}

/** The kind and all of its descendants (for pickers that must exclude them). */
export function kindAndDescendants(kinds: readonly ConceptKind[], kindId: string): Set<string> {
  const out = new Set<string>([kindId]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const k of listed(kinds)) {
      if (k.parent_kind_id && out.has(k.parent_kind_id) && !out.has(k.kind_id)) {
        out.add(k.kind_id);
        grew = true;
      }
    }
  }
  return out;
}

export interface ConceptGroup {
  /** Null for the Unkinded group. */
  kind: ConceptKind | null;
  concepts: ConceptListItem[];
}

/**
 * One page of search results under kind headings in tree order, with Unkinded
 * last. A concept's group is the kind the API returned for this caller; one
 * whose kind isn't in the visible list is unkinded.
 */
export function groupConceptsByKind(
  concepts: readonly ConceptListItem[],
  kinds: readonly ConceptKind[],
): ConceptGroup[] {
  const order = flattenKindTree(kindTree(kinds));
  const known = new Set(order.map((k) => k.kind_id));
  const groups: ConceptGroup[] = [];
  for (const kind of order) {
    const members = concepts.filter((c) => c.kind_id === kind.kind_id);
    if (members.length) groups.push({ kind, concepts: members });
  }
  const unkinded = concepts.filter((c) => !c.kind_id || !known.has(c.kind_id));
  if (unkinded.length) groups.push({ kind: null, concepts: unkinded });
  return groups;
}

// --- Lineage -------------------------------------------------------------------

export type LineageItem =
  | { type: "row"; row: LineageRow }
  /** Consecutive extractions from one parent document, newest first. */
  | { type: "fold"; rows: LineageRow[]; document: LineageInput | null }
  /** A merge row with the rows of the elements it absorbed. */
  | { type: "merge"; row: LineageRow; nested: LineageItem[] };

const EXTRACTIONS = new Set(["extraction", "code_extraction"]);

function sourceDocument(row: LineageRow): LineageInput | null {
  return row.inputs.find((i) => i.role === "derived_from" && i.entity_id) ?? null;
}

function documentKey(row: LineageRow): string | null {
  const doc = sourceDocument(row);
  return doc ? (doc.parent_entity_id ?? doc.entity_id ?? null) : null;
}

function fold(rows: readonly LineageRow[]): LineageItem[] {
  const items: LineageItem[] = [];
  let run: LineageRow[] = [];
  const flush = () => {
    if (run.length === 1) items.push({ type: "row", row: run[0] });
    else if (run.length > 1) items.push({ type: "fold", rows: run, document: sourceDocument(run[0]) });
    run = [];
  };
  for (const row of rows) {
    const key = EXTRACTIONS.has(row.activity) ? documentKey(row) : null;
    if (key && run.length && documentKey(run[0]) === key && run[0].activity === row.activity) {
      run.push(row);
      continue;
    }
    flush();
    if (key) run = [row];
    else items.push({ type: "row", row });
  }
  flush();
  return items;
}

/**
 * Rows as the trail shows them: consecutive extractions from one document fold
 * into one item, and rows reached through a merge nest under that merge row.
 * A row reached through an element no merge row names stays at the top level.
 */
export function groupLineage(rows: readonly LineageRow[]): LineageItem[] {
  const nestedFor = (merge: LineageRow): LineageRow[] => {
    const ids = new Set(merge.inputs.map((i) => i.element_id).filter(Boolean) as string[]);
    return rows.filter((r) => r.via && ids.has(r.via.element_id));
  };
  const nestedIds = new Set<number>();
  for (const row of rows) {
    if (row.activity === "merge") nestedFor(row).forEach((r) => nestedIds.add(r.provenance_id));
  }
  const top = rows.filter((r) => !nestedIds.has(r.provenance_id));
  const mergeRows = new Map(top.filter((r) => r.activity === "merge").map((r) => [r.provenance_id, r]));
  const out: LineageItem[] = [];
  let pending: LineageRow[] = [];
  const flush = () => {
    out.push(...fold(pending));
    pending = [];
  };
  for (const row of top) {
    if (mergeRows.has(row.provenance_id)) {
      flush();
      out.push({ type: "merge", row, nested: fold(nestedFor(row)) });
    } else {
      pending.push(row);
    }
  }
  flush();
  return out;
}

// --- Labels --------------------------------------------------------------------

const STATE_LABELS: Record<EdgeState, string> = {
  confirmed: "Confirmed",
  candidate: "Candidate",
  tombstoned: "Tombstoned",
};

/** State is always text; the colour is a second cue. */
export function stateLabel(state: EdgeState): string {
  return STATE_LABELS[state];
}

export function stateClass(state: EdgeState): string {
  return state === "confirmed" ? "text-success-fg" : state === "candidate" ? "text-warning-fg" : "text-danger-fg";
}

const ORIGIN_LABELS: Record<KindOrigin, string> = {
  induced: "Induced",
  code: "Code",
  manual: "Written by an owner",
  imported: "Imported",
  ossie: "Imported",
};

export function originLabel(origin: KindOrigin): string {
  return ORIGIN_LABELS[origin];
}

// --- Neighbours ------------------------------------------------------------------

export interface HierarchyItem {
  edgeId: string;
  state: EdgeState;
  peer: ConceptListItem;
  /** The relationship itself, for the row menu (re-type, flip). Absent in fixtures. */
  edge?: RelationshipEdge;
}

export interface RelatedGroup {
  type: string;
  items: HierarchyItem[];
}

export interface SplitNeighbours {
  broader: HierarchyItem[];
  narrower: HierarchyItem[];
  related: RelatedGroup[];
}

/**
 * Splits a concept's neighbours into broader, narrower and the rest. An
 * outgoing `broader` edge (or an incoming `narrower` one) names a broader
 * concept, and the reverse names a narrower one. Tombstoned edges are dropped.
 */
export function splitNeighbours(conceptId: string, neighbours: readonly Neighbour[]): SplitNeighbours {
  const out: SplitNeighbours = { broader: [], narrower: [], related: [] };
  const groups = new Map<string, HierarchyItem[]>();
  for (const n of neighbours) {
    if (n.edge.state === "tombstoned") continue;
    const item: HierarchyItem = { edgeId: n.edge.edge_id, state: n.edge.state, peer: n.peer, edge: n.edge };
    const outgoing = n.edge.from_concept_id === conceptId;
    const type = n.edge.type;
    if ((type === "broader" && outgoing) || (type === "narrower" && !outgoing)) out.broader.push(item);
    else if ((type === "broader" && !outgoing) || (type === "narrower" && outgoing)) out.narrower.push(item);
    else groups.set(type, [...(groups.get(type) ?? []), item]);
  }
  out.related = [...groups.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([type, items]) => ({ type, items }));
  return out;
}

// --- URLs ----------------------------------------------------------------------

/** The concept states `/ontology` shows unless the URL says otherwise. */
export const DEFAULT_CONCEPT_STATE = "confirmed,candidate";

/** `/ontology` with the given URL state; undefined and default values stay out of the query. */
export function ontologyHref(params: { kind?: string; q?: string; state?: string; offset?: number }): string {
  const qs = new URLSearchParams();
  if (params.kind) qs.set("kind", params.kind);
  if (params.q) qs.set("q", params.q);
  if (params.state && params.state !== DEFAULT_CONCEPT_STATE) qs.set("state", params.state);
  if (params.offset) qs.set("offset", String(params.offset));
  const query = qs.toString();
  return query ? `/ontology?${query}` : "/ontology";
}
