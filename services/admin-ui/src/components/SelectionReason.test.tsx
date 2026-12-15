import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ContextFunnel } from "./ContextFunnel";
import { ADMIN_FUNNEL, EXPLANATIONS, READER_FUNNEL } from "./fixtures-sandbox";
import { SelectionReason } from "./SelectionReason";

describe("SelectionReason", () => {
  it("shows the sentence, the label and the numbers behind it", () => {
    render(<SelectionReason explanation={EXPLANATIONS.reranked} />);
    expect(screen.getByTestId("selection-reason")).toHaveTextContent("reranked to 1st (0.94)");
    expect(screen.getByText("Computed by openCG")).toBeInTheDocument();
    expect(screen.getByText("Meaning rank").nextSibling).toHaveTextContent("5");
    expect(screen.getByText("Keyword score").nextSibling).toHaveTextContent("3.300");
    expect(screen.getByText("Rerank score").nextSibling).toHaveTextContent("0.940");
  });

  it("says when a leg found nothing", () => {
    render(<SelectionReason explanation={EXPLANATIONS.denseOnly} />);
    expect(screen.getByText("Keyword rank").nextSibling).toHaveTextContent("no match");
  });
});

describe("ContextFunnel", () => {
  it("heads the stages and lists the budget cuts by title", () => {
    render(<ContextFunnel funnel={READER_FUNNEL} />);
    expect(screen.getByRole("heading", { name: "How this context was built" })).toBeInTheDocument();
    expect(screen.getByText("Computed by openCG")).toBeInTheDocument();
    expect(screen.getByText("Travel policy")).toBeInTheDocument();
    expect(screen.getByText("Expense rules")).toBeInTheDocument();
  });

  it("shows the entitlement step only when the trace has it", () => {
    const { container, unmount } = render(<ContextFunnel funnel={READER_FUNNEL} />);
    expect(container.querySelector('[data-stage="entitlement"]')).toBeNull();
    unmount();
    const admin = render(<ContextFunnel funnel={ADMIN_FUNNEL} />);
    expect(admin.container.querySelector('[data-stage="entitlement"]')).toHaveTextContent("3");
  });
});
