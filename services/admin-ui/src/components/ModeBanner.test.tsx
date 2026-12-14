import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ModeBanner } from "./ModeBanner";

describe("ModeBanner", () => {
  it("leads with one line and keeps the rest behind Why?", () => {
    render(<ModeBanner />);
    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent("Unauthenticated mode — local use only.");
    expect(banner).not.toHaveTextContent("OPENCG__AUTH__MODE=oidc");
    expect(screen.getByRole("button", { name: /Why\?/ })).toHaveAttribute("aria-expanded", "false");
  });

  it("names the setting to change and links to the help page, not into docs/", () => {
    render(<ModeBanner />);
    fireEvent.click(screen.getByRole("button", { name: /Why\?/ }));

    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent("OPENCG__AUTH__MODE=oidc");
    expect(banner).not.toHaveTextContent("OPENCG__ADMIN_UI__PASSWORD");
    expect(screen.getByRole("link", { name: "Help and status" })).toHaveAttribute("href", "/help");
    // A reader of the admin UI has no repository checkout to open.
    expect(banner.textContent).not.toMatch(/docs\//);
  });

  it("cannot be dismissed", () => {
    render(<ModeBanner />);
    expect(screen.queryByRole("button", { name: /dismiss|close/i })).toBeNull();
  });
});
