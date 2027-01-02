import { render, screen, within } from "@testing-library/react";
import type { VectorSearchHit } from "@opencg/shared";
import { describe, expect, it } from "vitest";
import {
  VectorResultGroup,
  groupHitsByDocument,
  moreLikeThisHref,
  passageCountLine,
} from "./VectorResultGroup";

function hit(entityId: string, parent: string | null, chunk: number | null, score: number): VectorSearchHit {
  return {
    entity_id: entityId,
    score,
    source: "git",
    source_uri: `git://handbook/${parent ?? entityId}.md`,
    title: `Title of ${parent ?? entityId}`,
    classification: "internal",
    snippet: `Passage ${entityId}`,
    parent_entity_id: parent,
    chunk_index: chunk,
  };
}

// The spec's example: hits 1 and 4 are passages of document D, the other eight come from seven documents.
const hits = [
  hit("d-3", "D", 3, 0.95),
  hit("a-0", "A", 0, 0.9),
  hit("b-1", "B", 1, 0.85),
  hit("d-7", "D", 7, 0.8),
  hit("c-0", "C", 0, 0.75),
  hit("E", null, null, 0.7),
  hit("f-2", "F", 2, 0.65),
  hit("g-0", "G", 0, 0.6),
  hit("a-5", "A", 5, 0.55),
  hit("h-1", "H", 1, 0.5),
];

describe("groupHitsByDocument", () => {
  it("shows each document once, at its best hit's rank, with its passages in rank order", () => {
    const groups = groupHitsByDocument(hits);
    expect(groups.map((g) => g.documentId)).toEqual(["D", "A", "B", "C", "E", "F", "G", "H"]);
    expect(groups[0].hits.map((h) => [h.hit.entity_id, h.rank])).toEqual([
      ["d-3", 1],
      ["d-7", 4],
    ]);
    expect(groups[1].hits.map((h) => h.rank)).toEqual([2, 9]);
  });

  it("groups a whole-document hit by its own ID, with that document's passages", () => {
    const groups = groupHitsByDocument([hit("doc", null, null, 0.9), hit("doc-1", "doc", 1, 0.8)]);
    expect(groups).toHaveLength(1);
    expect(groups[0].hits.map((h) => h.rank)).toEqual([1, 2]);
  });

  it("keeps every hit and its order", () => {
    const flat = groupHitsByDocument(hits).flatMap((g) => g.hits);
    expect(flat).toHaveLength(hits.length);
    expect(new Set(flat.map((h) => h.rank)).size).toBe(hits.length);
  });
});

describe("passageCountLine", () => {
  it("counts passages and documents", () => {
    expect(passageCountLine(hits.length, groupHitsByDocument(hits).length)).toBe("10 passages from 8 documents");
    expect(passageCountLine(1, 1)).toBe("1 passage from 1 document");
    expect(passageCountLine(0, 0)).toBe("0 passages from 0 documents");
  });
});

describe("moreLikeThisHref", () => {
  it("searches for the passage's text with the same k, falling back to the title", () => {
    expect(moreLikeThisHref(hits[0], 20)).toBe("/vectors?q=Passage%20d-3&k=20");
    expect(moreLikeThisHref({ ...hits[0], snippet: "" }, 5)).toBe("/vectors?q=Title%20of%20D&k=5");
  });
});

describe("VectorResultGroup", () => {
  const [d] = groupHitsByDocument(hits);

  it("links the document title to its entity page and shows its source and classification", () => {
    render(<VectorResultGroup group={d} topK={10} />);
    const article = screen.getByRole("article", { name: "Title of D" });
    expect(within(article).getByRole("link", { name: "Title of D" })).toHaveAttribute("href", "/entities/D");
    expect(within(article).getByText("git://handbook/D.md")).toBeInTheDocument();
    expect(within(article).getByText("internal")).toBeInTheDocument();
  });

  it("shows the best passage, with the rest behind a disclosure", () => {
    const { container } = render(<VectorResultGroup group={d} topK={10} />);
    expect(screen.getByText("1 more passage from this document")).toBeInTheDocument();
    const details = container.querySelector("details");
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute("open");
    expect(within(details!).getByText("#4")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Passage 4" })).toHaveAttribute("href", "/entities/d-3");
    expect(screen.getByRole("link", { name: "Passage 8", hidden: true })).toHaveAttribute("href", "/entities/d-7");
  });

  it("has no disclosure for a document with one passage", () => {
    const { container } = render(<VectorResultGroup group={groupHitsByDocument(hits)[2]} topK={10} />);
    expect(container.querySelector("details")).toBeNull();
  });

  it("gives every passage a More like this link with the search's k", () => {
    render(<VectorResultGroup group={d} topK={20} />);
    const links = screen.getAllByRole("link", { name: "More like this", hidden: true });
    expect(links.map((l) => l.getAttribute("href"))).toEqual([
      "/vectors?q=Passage%20d-3&k=20",
      "/vectors?q=Passage%20d-7&k=20",
    ]);
  });
});
