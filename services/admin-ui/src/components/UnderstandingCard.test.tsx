import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { UnderstandingCard } from "./UnderstandingCard";

const text = "A whistleblowing policy that tells staff how to report wrongdoing in confidence.";
const meta = {
  model: "gemma4:31b",
  prompt_version: "understanding-v1",
  generated_at: "2026-12-11T09:00:00Z",
  input_truncated: false,
  clipped: false,
};

describe("UnderstandingCard", () => {
  it("shows the text, who wrote it and when, and the score", () => {
    render(<UnderstandingCard understanding={text} meta={meta} qualityScore={4.2} ratingCount={5} />);
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getByText("Written by gemma4:31b on 11 Dec 2026")).toBeInTheDocument();
    expect(screen.getByTestId("quality-score")).toHaveTextContent("4.2 · 5 ratings");
  });

  it("labels a provisional score and an unrated one", () => {
    const { rerender } = render(
      <UnderstandingCard understanding={text} meta={meta} qualityScore={3.5} ratingCount={2} />,
    );
    expect(screen.getByTestId("quality-score")).toHaveTextContent("Provisional · 2 ratings");
    rerender(<UnderstandingCard key="other" understanding={text} meta={meta} />);
    expect(screen.getByTestId("quality-score")).toHaveTextContent("Not rated yet");
  });

  it("says when only the first part was read", () => {
    render(<UnderstandingCard understanding={text} meta={{ ...meta, input_truncated: true }} />);
    expect(screen.getByText(/from the first part of the document/)).toBeInTheDocument();
  });

  it("says when there is no understanding, and why the last attempt failed", () => {
    render(<UnderstandingCard understanding={null} meta={{ last_error: "timeout" }} />);
    expect(screen.getByText("No understanding yet.")).toBeInTheDocument();
    expect(screen.getByText(/did not reply in time/)).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("updates the score and my rating in place after saving", async () => {
    const onRate = vi.fn().mockResolvedValue({
      quality_score: 3.67,
      quality_rating_count: 3,
      my_rating: { score: 2, comment: "Wrong owner.", created_at: "2026-12-11T10:00:00Z" },
    });
    render(
      <UnderstandingCard
        understanding={text}
        meta={meta}
        qualityScore={4.5}
        ratingCount={2}
        onRate={onRate}
      />,
    );
    fireEvent.click(screen.getByLabelText("2, mostly wrong"));
    fireEvent.change(screen.getByLabelText("Comment (optional)"), {
      target: { value: "Wrong owner." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onRate).toHaveBeenCalledWith(2, "Wrong owner."));
    await waitFor(() =>
      expect(screen.getByTestId("quality-score")).toHaveTextContent("3.7 · 3 ratings"),
    );
    expect(screen.getByTestId("my-rating")).toHaveTextContent("2 of 5");
  });

  it("shows the error the save resolves to", async () => {
    const onRate = vi.fn().mockResolvedValue("Save failed (403): not allowed");
    render(<UnderstandingCard understanding={text} meta={meta} onRate={onRate} />);
    fireEvent.click(screen.getByLabelText("5, exact"));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Save failed (403)");
    expect(screen.getByTestId("quality-score")).toHaveTextContent("Not rated yet");
  });
});
