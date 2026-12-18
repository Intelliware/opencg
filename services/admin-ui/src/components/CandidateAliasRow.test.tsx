import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { CandidateAliasRow } from "./CandidateAliasRow";

const alias = { label_id: "l1", value: "Money rail" };

describe("CandidateAliasRow", () => {
  it("fires callbacks with the label id", () => {
    const onPromote = vi.fn();
    const onReject = vi.fn();
    render(<CandidateAliasRow alias={alias} onPromote={onPromote} onReject={onReject} />);
    fireEvent.click(screen.getByRole("button", { name: "Promote alias Money rail" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject alias Money rail" }));
    expect(onPromote).toHaveBeenCalledWith("l1");
    expect(onReject).toHaveBeenCalledWith("l1");
  });

  it("describes Reject for assistive tech and as a tooltip", () => {
    render(<CandidateAliasRow alias={alias} onPromote={() => {}} onReject={() => {}} />);
    const reject = screen.getByRole("button", { name: "Reject alias Money rail" });
    expect(reject).toHaveAttribute("title", "Induction won't propose this alias for this kind again.");
    expect(reject).toHaveAccessibleDescription("Induction won't propose this alias for this kind again.");
  });

  it("disables both buttons when busy", () => {
    render(<CandidateAliasRow alias={alias} busy onPromote={() => {}} onReject={() => {}} />);
    for (const button of screen.getAllByRole("button")) expect(button).toBeDisabled();
  });
});
