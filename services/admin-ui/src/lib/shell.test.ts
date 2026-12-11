import { afterEach, describe, expect, it } from "vitest";

import {
  SIDEBAR_COOKIE,
  SIDEBAR_RAIL,
  SIDEBAR_WIDTH,
  isCollapsedCookie,
  shellOffset,
  writeCollapsedCookie,
} from "./shell";

afterEach(() => {
  document.cookie = `${SIDEBAR_COOKIE}=; path=/; max-age=0`;
});

describe("the sidebar cookie", () => {
  it("is collapsed only for the one value that says so", () => {
    expect(isCollapsedCookie("collapsed")).toBe(true);
    expect(isCollapsedCookie("expanded")).toBe(false);
    expect(isCollapsedCookie("")).toBe(false);
    // No cookie yet, or a value from some older build: start expanded.
    expect(isCollapsedCookie(undefined)).toBe(false);
    expect(isCollapsedCookie("true")).toBe(false);
  });

  it("round-trips through the document, so a reload reads back what was written", () => {
    writeCollapsedCookie(true);
    expect(document.cookie).toContain(`${SIDEBAR_COOKIE}=collapsed`);
    expect(isCollapsedCookie(readCookie())).toBe(true);

    writeCollapsedCookie(false);
    expect(isCollapsedCookie(readCookie())).toBe(false);
  });
});

describe("the content offset", () => {
  it("matches the sidebar's width in each state", () => {
    expect(shellOffset(false)).toBe(SIDEBAR_WIDTH);
    expect(shellOffset(false)).toBe("224px");
    expect(shellOffset(true)).toBe(SIDEBAR_RAIL);
    expect(shellOffset(true)).toBe("52px");
  });
});

function readCookie(): string | undefined {
  return document.cookie
    .split("; ")
    .find((pair) => pair.startsWith(`${SIDEBAR_COOKIE}=`))
    ?.split("=")[1];
}
