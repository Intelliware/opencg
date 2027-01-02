import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { OwnerTextNotice } from "./OwnerTextNotice";

describe("OwnerTextNotice", () => {
  it.each([
    ["concept", "Text you write here is shown to everyone who can see this concept."],
    [
      "kind-name",
      "A name you write is shown to everyone who can read the graph, including readers who can't see the documents this kind was induced from.",
    ],
    ["kind-definition", "Text you write here is shown to everyone who can see this kind."],
  ] as const)("says the exact text for %s", (field, text) => {
    render(<OwnerTextNotice field={field} />);
    expect(screen.getByRole("note")).toHaveTextContent(text);
  });
});
