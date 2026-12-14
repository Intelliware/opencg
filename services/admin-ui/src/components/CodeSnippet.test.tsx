import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CodeSnippet } from "./CodeSnippet";

afterEach(() => vi.unstubAllGlobals());

describe("CodeSnippet", () => {
  it("is a focusable, labelled region that copies its text", async () => {
    const writeText = vi.fn(async () => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    render(<CodeSnippet label="Cursor configuration" code='{ "url": "x" }' />);
    const region = screen.getByRole("region", { name: "Cursor configuration" });
    expect(region).toHaveAttribute("tabindex", "0");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Copy Cursor configuration" }));
    });
    expect(writeText).toHaveBeenCalledWith('{ "url": "x" }');
    expect(screen.getByRole("status")).toHaveTextContent("Cursor configuration copied");
  });
});
