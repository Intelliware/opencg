import { afterEach, describe, expect, it, vi } from "vitest";

class NotFound extends Error {}
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new NotFound("NEXT_NOT_FOUND");
  },
}));

import { render, screen } from "@testing-library/react";
import { Component, type ReactNode } from "react";

import E2EFault from "./page";

/** Stands in for the root error.tsx, which catches render errors in the browser. */
class Boundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    return this.state.error ? <p>caught: {this.state.error.message}</p> : this.props.children;
  }
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("the e2e fault route", () => {
  it("throws during render in dev with the flag", () => {
    vi.stubEnv("OPENCG__ADMIN_UI__TEST_ROUTES", "1");
    vi.stubEnv("OPENCG__ENVIRONMENT", "dev");
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(<Boundary>{E2EFault()}</Boundary>);
    expect(screen.getByText(/caught: Deliberate render error/)).toBeInTheDocument();
  });

  it.each([
    ["no flag", { OPENCG__ENVIRONMENT: "dev" }],
    ["an unset environment", { OPENCG__ADMIN_UI__TEST_ROUTES: "1", OPENCG__ENVIRONMENT: "" }],
    ["staging", { OPENCG__ADMIN_UI__TEST_ROUTES: "1", OPENCG__ENVIRONMENT: "staging" }],
    ["production", { OPENCG__ADMIN_UI__TEST_ROUTES: "1", OPENCG__ENVIRONMENT: "production" }],
  ])("is a 404 with %s", (_, env) => {
    vi.stubEnv("OPENCG__ADMIN_UI__TEST_ROUTES", "");
    for (const [key, value] of Object.entries(env)) vi.stubEnv(key, value);
    expect(() => E2EFault()).toThrow(NotFound);
  });
});
