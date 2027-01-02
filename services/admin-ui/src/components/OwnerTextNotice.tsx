export type OwnerTextField = "concept" | "kind-name" | "kind-definition";

const TEXTS: Record<OwnerTextField, string> = {
  concept: "Text you write here is shown to everyone who can see this concept.",
  "kind-name":
    "A name you write is shown to everyone who can read the graph, including readers who can't see the documents this kind was induced from.",
  "kind-definition": "Text you write here is shown to everyone who can see this kind.",
};

export function ownerTextNotice(field: OwnerTextField): string {
  return TEXTS[field];
}

/** Tells an owner who will read the text they are about to write. */
export function OwnerTextNotice({ field }: { field: OwnerTextField }) {
  return (
    <p role="note" className="rounded-md border bg-muted px-3 py-2 text-xs text-fg-muted">
      {TEXTS[field]}
    </p>
  );
}
