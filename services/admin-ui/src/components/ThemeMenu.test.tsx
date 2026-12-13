import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ThemeMenu } from "./ThemeMenu";
import { DropdownMenu, DropdownMenuContent } from "@/components/ui/dropdown-menu";

const setTheme = vi.fn();

vi.mock("next-themes", () => ({
  useTheme: () => ({ theme: "system", setTheme }),
}));

function renderMenu() {
  return render(
    <DropdownMenu open modal={false}>
      <DropdownMenuContent>
        <ThemeMenu />
      </DropdownMenuContent>
    </DropdownMenu>,
  );
}

describe("ThemeMenu", () => {
  it("offers Light, Dark and System as one radio group", () => {
    renderMenu();
    expect(screen.getAllByRole("menuitemradio").map((item) => item.textContent)).toEqual([
      "Light",
      "Dark",
      "System",
    ]);
  });

  it("marks the current choice as selected", () => {
    renderMenu();
    expect(screen.getByRole("menuitemradio", { name: "System" })).toHaveAttribute("aria-checked", "true");
  });

  it.each([
    ["Light", "light"],
    ["Dark", "dark"],
    ["System", "system"],
  ])("sets the theme to %s", (label, value) => {
    setTheme.mockClear();
    renderMenu();
    // Chosen with the keyboard: jsdom has no PointerEvent, and this is the
    // path the shell is built for anyway.
    const item = screen.getByRole("menuitemradio", { name: label });
    item.focus();
    fireEvent.keyDown(item, { key: "Enter" });
    expect(setTheme).toHaveBeenCalledWith(value);
  });
});
