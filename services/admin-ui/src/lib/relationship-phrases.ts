// How a relationship type reads between two concept names: "Ledger uses General ledger".

const PHRASES: Record<string, string> = {
  broader: "is broader than",
  calls: "calls",
  causes: "causes",
  defined_in: "is defined in",
  depends_on: "depends on",
  derived_from: "is derived from",
  implemented_by: "is implemented by",
  implements: "implements",
  mentions: "mentions",
  narrower: "is narrower than",
  part_of: "is part of",
  references: "references",
  related_to: "is related to",
  supersedes: "supersedes",
  uses: "uses",
};

/** The verb phrase for a relationship type; an unknown type reads as its words. */
export function relationshipPhrase(type: string): string {
  return PHRASES[type] ?? type.replace(/_/g, " ");
}
