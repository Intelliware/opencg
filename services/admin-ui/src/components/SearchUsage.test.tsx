import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SearchUsage } from "./SearchUsage";

const usage = { model: "nomic-embed-text", provider: "ollama", tokensIn: 7 };

function term(label: string) {
  return screen.getByText(label, { selector: "dt" }).nextElementSibling as HTMLElement;
}

describe("SearchUsage", () => {
  it("labels the four values in plain words, with no raw field names", () => {
    const { container } = render(<SearchUsage {...usage} costUsd={0.000123} />);
    expect(term("Embedding model")).toHaveTextContent("nomic-embed-text");
    expect(term("Provider")).toHaveTextContent("ollama");
    expect(term("Query tokens")).toHaveTextContent("7");
    expect(within(term("Estimated cost")).getByTestId("cost-value")).toHaveTextContent("$0.000123");
    expect(container.textContent).not.toMatch(/tokens_in|cost_usd/);
  });

  it("explains what the search spent", () => {
    render(<SearchUsage {...usage} costUsd={0} />);
    expect(screen.getByText("What’s this?")).toBeInTheDocument();
    expect(screen.getByText("Each search turns your query into a vector once. This is what that cost.")).toBeInTheDocument();
  });

  it("shows the cost by provider beneath", () => {
    render(<SearchUsage {...usage} costUsd={0} />);
    const breakdown = screen.getByTestId("cost-breakdown");
    expect(within(breakdown).getByRole("cell", { name: "ollama" })).toBeInTheDocument();
  });

  it("marks an unpriced search as unpriced, never free", () => {
    render(<SearchUsage {...usage} costUsd={null} />);
    expect(within(term("Estimated cost")).getByText("unpriced")).toBeInTheDocument();
  });

  it("shows a dash and no breakdown when the pipeline recorded no cost", () => {
    render(<SearchUsage {...usage} />);
    expect(term("Estimated cost")).toHaveTextContent("—");
    expect(screen.queryByTestId("cost-breakdown")).toBeNull();
  });
});
