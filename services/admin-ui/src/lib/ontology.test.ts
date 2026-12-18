import type { ConceptKind, ConceptListItem, LineageRow, Neighbour } from "@opencg/shared";
import { describe, expect, it } from "vitest";

import { flattenKindTree, splitNeighbours, stateLabel, originLabel, groupConceptsByKind, groupLineage, kindAndDescendants, kindTrail, kindTree } from "./ontology";

function kind(id: string, parent: string | null = null, extra: Partial<ConceptKind> = {}): ConceptKind {
  return {
    kind_id: id,
    tenant: "default",
    name: id.toUpperCase(),
    aliases: [],
    parent_kind_id: parent,
    origin: "manual",
    state: "confirmed",
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...extra,
  };
}

function concept(id: string, kindId: string | null): ConceptListItem {
  return { concept_id: id, tenant: "default", name: id, state: "confirmed", aliases: [], kind_id: kindId, updated_at: "2026-12-01T00:00:00Z" };
}

describe("kindTrail", () => {
  const kinds = [kind("a"), kind("b", "a"), kind("c", "b")];

  it("lists the kind and its parents, top first", () => {
    expect(kindTrail(kinds, "c").map((k) => k.kind_id)).toEqual(["a", "b", "c"]);
  });

  it("stops at a hidden parent, so the kind reads as top-level", () => {
    expect(kindTrail([kind("b", "a"), kind("c", "b")], "c").map((k) => k.kind_id)).toEqual(["b", "c"]);
  });

  it("stops at a parent cycle", () => {
    const cyc = [kind("a", "c"), kind("b", "a"), kind("c", "b")];
    expect(kindTrail(cyc, "c").map((k) => k.kind_id)).toEqual(["a", "b", "c"]);
  });

  it("is empty for an unknown or missing kind", () => {
    expect(kindTrail(kinds, "zzz")).toEqual([]);
    expect(kindTrail(kinds, null)).toEqual([]);
  });

  it("skips a tombstoned parent", () => {
    expect(kindTrail([kind("a", null, { state: "tombstoned" }), kind("b", "a")], "b").map((k) => k.kind_id)).toEqual(["b"]);
  });
});

describe("kindTree", () => {
  it("nests kinds under their visible parent", () => {
    const tree = kindTree([kind("a"), kind("b", "a"), kind("c", "a"), kind("d")]);
    expect(tree.map((n) => n.kind.kind_id)).toEqual(["a", "d"]);
    expect(tree[0].children.map((n) => n.kind.kind_id)).toEqual(["b", "c"]);
  });

  it("makes a kind with a hidden parent top-level", () => {
    expect(kindTree([kind("b", "hidden")]).map((n) => n.kind.kind_id)).toEqual(["b"]);
  });

  it("shows each kind of a parent cycle exactly once", () => {
    const flat = flattenKindTree(kindTree([kind("a", "b"), kind("b", "a")]));
    expect(flat.map((k) => k.kind_id).sort()).toEqual(["a", "b"]);
  });

  it("omits tombstoned kinds", () => {
    expect(kindTree([kind("a", null, { state: "tombstoned" })])).toEqual([]);
  });
});

describe("kindAndDescendants", () => {
  it("includes the kind and every descendant", () => {
    const set = kindAndDescendants([kind("a"), kind("b", "a"), kind("c", "b"), kind("d")], "a");
    expect([...set].sort()).toEqual(["a", "b", "c"]);
  });
});

describe("groupConceptsByKind", () => {
  it("groups in tree order with Unkinded last, hidden kinds counting as unkinded", () => {
    const kinds = [kind("b"), kind("a")];
    const groups = groupConceptsByKind([concept("1", "b"), concept("2", null), concept("3", "a"), concept("4", "hidden")], kinds);
    expect(groups.map((g) => g.kind?.kind_id ?? "unkinded")).toEqual(["a", "b", "unkinded"]);
    expect(groups[2].concepts.map((c) => c.concept_id)).toEqual(["2", "4"]);
  });

  it("returns no groups for no results", () => {
    expect(groupConceptsByKind([], [kind("a")])).toEqual([]);
  });
});

function row(id: number, activity: LineageRow["activity"], extra: Partial<LineageRow> = {}): LineageRow {
  return {
    provenance_id: id,
    target_kind: "concept",
    target_id: "c1",
    activity,
    activity_id: `act-${id}`,
    agent: "model",
    detail: {},
    at: "2026-12-04T00:00:00Z",
    backfilled: false,
    inputs: [],
    ...extra,
  };
}

const fromDoc = (doc: string, chunk: string) => [
  { role: "derived_from" as const, entity_id: chunk, parent_entity_id: doc, title: doc },
];

describe("groupLineage", () => {
  it("folds consecutive extractions from one parent document", () => {
    const items = groupLineage([
      row(1, "extraction", { inputs: fromDoc("d1", "k1") }),
      row(2, "extraction", { inputs: fromDoc("d1", "k2") }),
      row(3, "extraction", { inputs: fromDoc("d2", "k3") }),
      row(4, "classification"),
    ]);
    expect(items.map((i) => i.type)).toEqual(["fold", "row", "row"]);
    expect(items[0].type === "fold" && items[0].rows).toHaveLength(2);
  });

  it("doesn't fold extractions that an edit separates", () => {
    const items = groupLineage([
      row(1, "extraction", { inputs: fromDoc("d1", "k1") }),
      row(2, "edit"),
      row(3, "extraction", { inputs: fromDoc("d1", "k2") }),
    ]);
    expect(items.map((i) => i.type)).toEqual(["row", "row", "row"]);
  });

  it("nests rows reached through a merge under the merge row", () => {
    const merge = row(10, "merge", { inputs: [{ role: "derived_from", element_kind: "concept", element_id: "old" }] });
    const old = row(5, "extraction", { target_id: "old", via: { element_kind: "concept", element_id: "old" } });
    const items = groupLineage([merge, row(7, "edit"), old]);
    expect(items.map((i) => i.type)).toEqual(["merge", "row"]);
    const first = items[0];
    expect(first.type === "merge" && first.nested).toHaveLength(1);
  });

  it("keeps a via row at top level when no merge row names it", () => {
    const orphan = row(5, "extraction", { via: { element_kind: "concept", element_id: "old" } });
    expect(groupLineage([orphan]).map((i) => i.type)).toEqual(["row"]);
  });

  it("returns nothing for nothing", () => {
    expect(groupLineage([])).toEqual([]);
  });
});

describe("splitNeighbours", () => {
  const edge = (id: string, type: string, from: string, to: string, state: "confirmed" | "candidate" | "tombstoned" = "confirmed") => ({
    edge_id: id, tenant: "default", type, from_concept_id: from, to_concept_id: to, state, confidence: 1,
    created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z",
  });
  const n = (e: ReturnType<typeof edge>, peer: string): Neighbour => ({ edge: e, peer: concept(peer, null), evidence_entity_ids: [] });

  it("reads an outgoing broader edge as broader and an incoming one as narrower", () => {
    const split = splitNeighbours("me", [
      n(edge("e1", "broader", "me", "up"), "up"),
      n(edge("e2", "broader", "down", "me"), "down"),
      n(edge("e3", "narrower", "me", "down2"), "down2"),
      n(edge("e4", "narrower", "up2", "me"), "up2"),
    ]);
    expect(split.broader.map((i) => i.peer.concept_id)).toEqual(["up", "up2"]);
    expect(split.narrower.map((i) => i.peer.concept_id)).toEqual(["down", "down2"]);
    expect(split.related).toEqual([]);
  });

  it("groups other neighbours by type and drops tombstoned edges", () => {
    const split = splitNeighbours("me", [
      n(edge("e1", "related_to", "me", "x"), "x"),
      n(edge("e2", "depends_on", "me", "y"), "y"),
      n(edge("e3", "related_to", "z", "me", "candidate"), "z"),
      n(edge("e4", "related_to", "me", "gone", "tombstoned"), "gone"),
    ]);
    expect(split.related.map((g) => [g.type, g.items.length])).toEqual([["depends_on", 1], ["related_to", 2]]);
  });
});

describe("labels", () => {
  it("words state and origin in plain text", () => {
    expect(stateLabel("candidate")).toBe("Candidate");
    expect(originLabel("manual")).toBe("Written by an owner");
  });
});
