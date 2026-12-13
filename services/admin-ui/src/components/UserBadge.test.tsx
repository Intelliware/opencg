import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { UserBadge } from "./UserBadge";

describe("UserBadge", () => {
  it("shows the principal and roles", () => {
    render(<UserBadge principal="alice" roles={["admin", "reader"]} />);
    expect(screen.getByText("alice")).toBeInTheDocument();
    expect(screen.getByText("admin, reader")).toBeInTheDocument();
  });

  it("says when the principal has no roles", () => {
    render(<UserBadge principal="carol" roles={[]} />);
    expect(screen.getByText("no roles")).toBeInTheDocument();
  });

  it("shows the tenant after the roles", () => {
    render(<UserBadge principal="dave" roles={["admin", "reader"]} tenant="acme" />);
    expect(screen.getByText("admin, reader · acme")).toBeInTheDocument();
  });

  it("claims no accessible name of its own: the button around it is named", () => {
    const { container } = render(<UserBadge principal="alice" roles={["admin"]} />);
    expect(container.querySelector("[aria-label]")).toBeNull();
  });

  it("is the avatar alone in compact mode", () => {
    const { container } = render(<UserBadge principal="alice" roles={["admin"]} compact />);
    expect(container.textContent).toBe("a");
    expect(screen.queryByText("admin")).toBeNull();
  });
});
