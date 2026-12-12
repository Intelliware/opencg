import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { RatingControl } from "./RatingControl";

describe("RatingControl", () => {
  it("is a fieldset of five labelled radio buttons", () => {
    render(<RatingControl onSave={vi.fn()} />);
    const group = screen.getByRole("group", {
      name: "How well does this capture the document?",
    });
    expect(group).toBeInTheDocument();
    const radios = screen.getAllByRole("radio");
    expect(radios).toHaveLength(5);
    expect(screen.getByLabelText("1, wrong")).toBeInTheDocument();
    expect(screen.getByLabelText("5, exact")).toBeInTheDocument();
    // The comment and Save appear only once a score is picked.
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("saves a score with a trimmed comment", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<RatingControl onSave={onSave} />);
    fireEvent.click(screen.getByLabelText("2, mostly wrong"));
    fireEvent.change(screen.getByLabelText("Comment (optional)"), {
      target: { value: "  Misses the escalation step.  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(2, "Misses the escalation step."));
    await waitFor(() => expect(screen.getByTestId("my-rating")).toHaveTextContent("2 of 5"));
  });

  it("submits on Enter from the form (keyboard)", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<RatingControl onSave={onSave} />);
    fireEvent.click(screen.getByLabelText("3, partly right"));
    fireEvent.submit(screen.getByTestId("rating-control"));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(3, null));
  });

  it("shows the caller's current rating and comment", () => {
    render(<RatingControl onSave={vi.fn()} myScore={4} myComment="Close." />);
    expect(screen.getByLabelText("4, mostly right")).toBeChecked();
    expect(screen.getByTestId("my-rating")).toHaveTextContent("Your rating: 4 of 5");
    expect(screen.getByLabelText("Comment (optional)")).toHaveValue("Close.");
    // Nothing changed yet, so nothing to save.
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("disables Save over 500 characters", () => {
    render(<RatingControl onSave={vi.fn()} initialScore={3} />);
    fireEvent.change(screen.getByLabelText("Comment (optional)"), {
      target: { value: "x".repeat(501) },
    });
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText("501 / 500")).toBeInTheDocument();
  });

  it("shows the save error", async () => {
    const onSave = vi.fn().mockResolvedValue("Save failed (409): no understanding");
    render(<RatingControl onSave={onSave} initialScore={1} />);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Save failed (409)");
    expect(screen.queryByTestId("my-rating")).not.toBeInTheDocument();
  });

  it("is read-only without onSave", () => {
    render(<RatingControl myScore={3} />);
    for (const radio of screen.getAllByRole("radio")) expect(radio).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });
});
