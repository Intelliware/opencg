// The keyboard shortcut table in docs/ADMIN_UI.md lists exactly the shortcut
// map, in its order (the "Documentation matches the shortcut map" scenario).
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { SHORTCUTS } from "@/lib/shortcuts";

const DOC = join(process.cwd(), "../../docs/ADMIN_UI.md");

/** The map's `Kbd` notation as the doc writes it: "`G` then `O`", "`⌘K` or `Ctrl+K`". */
function docKeys(keys: string): string {
  return keys
    .split(" ")
    .map((step) => {
      if (step.startsWith("mod+")) {
        const key = step.slice("mod+".length).toUpperCase();
        return `\`⌘${key}\` or \`Ctrl+${key}\``;
      }
      if (step === "esc") return "`Esc`";
      if (step.startsWith("shift+")) return `\`Shift+${step.slice("shift+".length).toUpperCase()}\``;
      return `\`${step.toUpperCase()}\``;
    })
    .join(" then ");
}

/** The rows of the first table under "## Keyboard shortcuts", as [keys, description]. */
function documentedShortcuts(markdown: string): string[][] {
  const section = markdown.split(/^## /m).find((part) => part.startsWith("Keyboard shortcuts\n"));
  if (!section) throw new Error(`${DOC} has no "## Keyboard shortcuts" section`);
  const rows = section
    .split("\n")
    .filter((line) => line.startsWith("|"))
    .map((line) =>
      line
        .slice(1, -1)
        .split("|")
        .map((cell) => cell.trim()),
    );
  // The header row and the |---| separator.
  return rows.slice(2);
}

describe("docs/ADMIN_UI.md's keyboard shortcut table", () => {
  it("lists exactly the shortcut map, in order", () => {
    const documented = documentedShortcuts(readFileSync(DOC, "utf8"));
    expect(documented).toEqual(SHORTCUTS.map((shortcut) => [docKeys(shortcut.keys), shortcut.description]));
  });

  it("writes keys the way the doc does", () => {
    expect(docKeys("mod+k")).toBe("`⌘K` or `Ctrl+K`");
    expect(docKeys("g o")).toBe("`G` then `O`");
    expect(docKeys("esc")).toBe("`Esc`");
    expect(docKeys("/")).toBe("`/`");
    expect(docKeys("shift+x")).toBe("`Shift+X`");
  });
});
