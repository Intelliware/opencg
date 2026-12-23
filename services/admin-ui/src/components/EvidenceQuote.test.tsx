import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { EvidenceRef } from "@opencg/shared";
import { EvidenceQuote, evidenceLabel } from "./EvidenceQuote";

const ref = (n: number, extra: Partial<EvidenceRef> = {}): EvidenceRef => ({
  entity_id: `chunk-${n}`,
  title: `Chunk ${n}`,
  document_id: `doc-${n}`,
  document_title: `Document ${n}`,
  source_uri: `git://repo/doc-${n}.md#chunk=1`,
  ...extra,
});

describe("evidenceLabel", () => {
  it("prefers the document title, then the entity title, the URI's last segment, a placeholder", () => {
    expect(evidenceLabel(ref(1))).toBe("Document 1");
    expect(evidenceLabel(ref(1, { document_title: null }))).toBe("Chunk 1");
    expect(evidenceLabel(ref(1, { document_title: null, title: null }))).toBe("chunk=1");
    expect(evidenceLabel(ref(1, { document_title: null, title: null, source_uri: null }))).toBe("Untitled source");
  });
});

describe("EvidenceQuote", () => {
  it("links the document, shows the heading and quotes the span linked to the chunk", () => {
    render(<EvidenceQuote evidence={[ref(1, { heading_path: "Monitoring > Thresholds", span: "two approvers" })]} />);
    expect(screen.getByRole("link", { name: "Document 1" })).toHaveAttribute("href", "/entities/doc-1");
    expect(screen.getByText(/Monitoring › Thresholds/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "“two approvers”" })).toHaveAttribute("href", "/entities/chunk-1");
  });

  it("shows the title alone without a span", () => {
    render(<EvidenceQuote evidence={[ref(1)]} />);
    expect(screen.getByRole("link", { name: "Document 1" })).toBeInTheDocument();
    expect(screen.getAllByRole("link")).toHaveLength(1);
  });

  it("collapses links past the third behind +N more", () => {
    render(<EvidenceQuote evidence={[1, 2, 3, 4, 5].map((n) => ref(n))} />);
    expect(screen.getAllByRole("link")).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: "+2 more" }));
    expect(screen.getAllByRole("link")).toHaveLength(5);
  });

  it("renders nothing without evidence", () => {
    const { container } = render(<EvidenceQuote evidence={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
