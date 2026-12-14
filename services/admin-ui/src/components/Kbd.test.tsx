import { render } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Kbd } from "./Kbd";
import { PLATFORM_SCRIPT } from "@/lib/platform";

afterEach(() => {
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute("data-platform");
});

function onPlatform(platform: string) {
  vi.stubGlobal("navigator", { platform, userAgent: "" });
}

describe("Kbd", () => {
  it("renders the same markup whatever the platform, so hydration cannot mismatch", () => {
    onPlatform("MacIntel");
    const mac = renderToString(<Kbd keys="mod+k" />);
    onPlatform("Win32");
    const windows = renderToString(<Kbd keys="mod+k" />);
    expect(mac).toBe(windows);
  });

  it("carries both labels, and marks which one each platform shows", () => {
    const { container } = render(<Kbd keys="mod+k" />);
    const [mac, other] = container.querySelectorAll("kbd > span");
    expect(mac.textContent).toBe("⌘K");
    expect(mac.className).toContain("mac:visible");
    expect(other.textContent).toBe("Ctrl K");
    expect(other.className).toContain("mac:invisible");
  });

  it("draws one cap per step of a sequence, with no platform split", () => {
    const { container } = render(<Kbd keys="g e" />);
    expect([...container.querySelectorAll("kbd")].map((kbd) => kbd.textContent)).toEqual(["G", "E"]);
    expect(container.querySelectorAll("kbd > span")).toHaveLength(0);
  });

  it("never breaks a chord across lines", () => {
    const { container } = render(<Kbd keys="mod+k" />);
    expect(container.querySelector("kbd")).toHaveClass("whitespace-nowrap");
  });

  it("names the keys people read rather than the codes", () => {
    const { container } = render(<Kbd keys="esc" />);
    expect(container.textContent).toBe("Esc");
  });
});

describe("the platform script", () => {
  const run = () => new Function(PLATFORM_SCRIPT)();

  it.each([
    ["MacIntel", "mac"],
    ["iPhone", "mac"],
    ["Win32", "other"],
    ["Linux x86_64", "other"],
  ])("marks %s as %s", (platform, expected) => {
    onPlatform(platform);
    run();
    expect(document.documentElement.getAttribute("data-platform")).toBe(expected);
  });

  it("prefers User-Agent Client Hints where the browser has them", () => {
    vi.stubGlobal("navigator", { platform: "", userAgent: "", userAgentData: { platform: "macOS" } });
    run();
    expect(document.documentElement.getAttribute("data-platform")).toBe("mac");
  });

  it("never throws, even without a navigator", () => {
    vi.stubGlobal("navigator", undefined);
    expect(run).not.toThrow();
  });
});
