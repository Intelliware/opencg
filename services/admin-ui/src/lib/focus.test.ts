import { afterEach, describe, expect, it } from "vitest";

import { returnTarget } from "./focus";

afterEach(() => {
  document.body.innerHTML = "";
});

describe("returnTarget", () => {
  it("returns the element that had focus", () => {
    document.body.innerHTML = '<button id="opener">Search</button>';
    expect(returnTarget(document.getElementById("opener"))).toBe(document.getElementById("opener"));
  });

  it("stands a menu's trigger in for a menu item, which is gone once the dialog closes", () => {
    document.body.innerHTML = `
      <button id="user-menu">Signed in as alice</button>
      <div role="menu" aria-labelledby="user-menu"><div role="menuitem" id="item">Keyboard shortcuts</div></div>`;
    expect(returnTarget(document.getElementById("item"))).toBe(document.getElementById("user-menu"));
  });

  it("has nothing to return to when the body had focus", () => {
    expect(returnTarget(document.body)).toBeNull();
    expect(returnTarget(null)).toBeNull();
  });
});
