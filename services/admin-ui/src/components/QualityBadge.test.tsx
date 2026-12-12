import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { QualityBadge, qualityText } from "./QualityBadge";

describe("qualityText", () => {
  it("labels rated, provisional and unrated scores", () => {
    expect(qualityText(4.2, 5)).toBe("4.2 · 5 ratings");
    expect(qualityText(3.5, 2)).toBe("Provisional · 2 ratings");
    expect(qualityText(5, 1)).toBe("Provisional · 1 rating");
    expect(qualityText(null, 0)).toBe("Not rated yet");
  });
});

describe("QualityBadge", () => {
  it("shows the score with its count for screen readers", () => {
    render(<QualityBadge score={4.2} count={5} />);
    expect(screen.getByTestId("quality-badge")).toHaveTextContent("4.2");
    expect(screen.getByTestId("quality-badge")).toHaveTextContent("5 ratings");
  });

  it("marks a provisional score", () => {
    render(<QualityBadge score={3.5} count={2} />);
    expect(screen.getByTestId("quality-badge")).toHaveTextContent("provisional");
  });

  it("renders nothing for an unrated document", () => {
    const { container } = render(<QualityBadge score={null} count={0} />);
    expect(container).toBeEmptyDOMElement();
  });
});
