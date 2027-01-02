import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { KindBadge } from "./KindBadge";

const kind = { name: "Card", state: "confirmed" as const, origin: "induced" as const };

describe("KindBadge", () => {
  it("shows just the name for a confirmed kind", () => {
    render(<KindBadge kind={kind} />);
    expect(screen.getByText("Card")).toBeInTheDocument();
    expect(screen.queryByText("Confirmed")).toBeNull();
  });

  it("says Candidate in text", () => {
    render(<KindBadge kind={{ ...kind, state: "candidate" }} />);
    expect(screen.getByText("Candidate")).toBeInTheDocument();
  });

  it("can always show the state and the origin in plain words", () => {
    render(<KindBadge kind={{ ...kind, origin: "manual" }} showState="always" showOrigin />);
    expect(screen.getByText("Confirmed")).toBeInTheDocument();
    expect(screen.getByText("Written by an owner")).toBeInTheDocument();
  });
});
