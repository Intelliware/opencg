import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DescriptionEditor } from "./DescriptionEditor";

describe("DescriptionEditor", () => {
  it("shows the text and no Edit button for readers", () => {
    render(<DescriptionEditor description="What this is for." source="front_matter" />);
    expect(screen.getByText("What this is for.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.getByText("from the document's summary")).toBeInTheDocument();
  });

  it("says when there is no description", () => {
    render(<DescriptionEditor description={null} />);
    expect(screen.getByText("No description.")).toBeInTheDocument();
  });

  it("lets an admin edit and save, trimmed and on one line", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<DescriptionEditor description="Old." canEdit onSave={onSave} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const box = screen.getByLabelText("Description");
    fireEvent.change(box, { target: { value: "  New\ntext.  " } });
    expect(screen.getByText("9 / 300")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith("New text."));
    await waitFor(() => expect(screen.queryByLabelText("Description")).not.toBeInTheDocument());
  });

  it("disables Save when empty or over 300 characters", () => {
    render(<DescriptionEditor description="x" canEdit onSave={vi.fn()} initialEditing />);
    const box = screen.getByLabelText("Description");
    fireEvent.change(box, { target: { value: "   " } });
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(box, { target: { value: "y".repeat(301) } });
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText("301 / 300")).toBeInTheDocument();
  });

  it("Cancel restores the view without saving", () => {
    const onSave = vi.fn();
    render(<DescriptionEditor description="Keep me." canEdit onSave={onSave} initialEditing />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("Keep me.")).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it("shows the save error and stays in the editor", async () => {
    const onSave = vi.fn().mockResolvedValue("Save failed (422): too long");
    render(<DescriptionEditor description="x" canEdit onSave={onSave} initialEditing />);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Save failed (422): too long");
    expect(screen.getByLabelText("Description")).toBeInTheDocument();
  });

  it("shows who edited it, the document's own text and Reset", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(
      <DescriptionEditor
        description="Admin text."
        derived="The document's summary."
        source="edited"
        editedBy="alice"
        editedAt="2026-12-11T10:00:00Z"
        canEdit
        onSave={onSave}
      />,
    );
    expect(screen.getByText(/Edited by alice on/)).toBeInTheDocument();
    expect(screen.getByText("Document's own text")).toBeInTheDocument();
    expect(screen.getByText("The document's summary.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reset to the document's own text" }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(null));
  });

  it("offers no Reset to readers", () => {
    render(<DescriptionEditor description="Admin text." derived="Own." source="edited" />);
    expect(
      screen.queryByRole("button", { name: "Reset to the document's own text" }),
    ).not.toBeInTheDocument();
  });
});
