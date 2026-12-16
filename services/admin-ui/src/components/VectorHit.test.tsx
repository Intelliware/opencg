import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { VectorHit } from "./VectorHit";

const hit = {
  entity_id: "e1",
  score: 0.7321,
  source: "git",
  source_uri: "git://x/y",
  title: "y",
  classification: "internal",
  snippet: "hello",
  collection: "default__git",
  parent_entity_id: "doc-1",
  chunk_index: 2,
};

describe("VectorHit", () => {
  it("renders rank, snippet and score", () => {
    render(<VectorHit hit={hit} rank={1} />);
    expect(screen.getByText("#1")).toBeInTheDocument();
    expect(screen.getByText("hello")).toBeInTheDocument();
    expect(screen.getByText("0.7321")).toBeInTheDocument();
  });

  it("renders 4 decimal places of score even for tiny values", () => {
    render(<VectorHit hit={{ ...hit, score: 0.001 }} rank={1} />);
    expect(screen.getByText("0.0010")).toBeInTheDocument();
  });

  it("links a passage to its chunk's entity page, numbered from 1", () => {
    render(<VectorHit hit={hit} rank={1} />);
    expect(screen.getByRole("link", { name: "Passage 3" })).toHaveAttribute("href", "/entities/e1");
  });

  it("has no passage link for a whole-document hit, whose title already links to it", () => {
    render(<VectorHit hit={{ ...hit, parent_entity_id: null, chunk_index: null }} rank={1} />);
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("hides More like this without a search to link to", () => {
    render(<VectorHit hit={hit} rank={1} />);
    expect(screen.queryByText("More like this")).toBeNull();
    expect(screen.queryByText(/show neighbours/i)).toBeNull();
  });

  it("makes More like this a link to its search", () => {
    render(<VectorHit hit={hit} rank={1} moreLikeThisHref="/vectors?q=hello&k=10" />);
    expect(screen.getByRole("link", { name: "More like this" })).toHaveAttribute("href", "/vectors?q=hello&k=10");
  });
});
