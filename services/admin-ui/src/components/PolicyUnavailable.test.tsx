import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PolicyUnavailable } from "./PolicyUnavailable";

describe("PolicyUnavailable", () => {
  it("says the access policy is unavailable", () => {
    render(<PolicyUnavailable />);
    expect(screen.getByRole("alert")).toHaveTextContent("Access policy unavailable.");
  });
});
