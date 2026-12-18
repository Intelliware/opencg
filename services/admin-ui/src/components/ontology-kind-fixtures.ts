import type { ConceptKind } from "@opencg/shared";

export function fixtureKind(
  id: string,
  name: string,
  parent: string | null = null,
  state: ConceptKind["state"] = "confirmed",
  extra: Partial<ConceptKind> = {},
): ConceptKind {
  return {
    kind_id: id,
    tenant: "default",
    name,
    aliases: [],
    parent_kind_id: parent,
    origin: "induced",
    state,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...extra,
  };
}

export const fixtureKinds: ConceptKind[] = [
  fixtureKind("product", "Product"),
  fixtureKind("card", "Card", "product"),
  fixtureKind("rail", "Payment rail", "product"),
  fixtureKind("wire", "Wire", "rail"),
  fixtureKind("code", "Code"),
  fixtureKind("reg", "Regulatory control", null, "candidate"),
  fixtureKind("old", "Retired kind", null, "tombstoned"),
];
