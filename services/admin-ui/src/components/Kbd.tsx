import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

type Platform = "mac" | "other";

const LABELS: Record<string, Record<Platform, string>> = {
  mod: { mac: "⌘", other: "Ctrl" },
  shift: { mac: "⇧", other: "Shift" },
  alt: { mac: "⌥", other: "Alt" },
  esc: { mac: "Esc", other: "Esc" },
  enter: { mac: "↵", other: "↵" },
  up: { mac: "↑", other: "↑" },
  down: { mac: "↓", other: "↓" },
};

function label(token: string, platform: Platform): string {
  return LABELS[token]?.[platform] ?? token.toUpperCase();
}

const BOX =
  "inline-grid min-w-5 place-items-center whitespace-nowrap rounded border border-border bg-muted px-1 font-sans text-xs font-medium leading-5 text-fg-muted";

export interface KbdProps extends Omit<ComponentProps<"span">, "children"> {
  /**
   * Keys in the shortcut map's notation: a space between the steps of a
   * sequence ("g e"), `+` within a chord ("mod+k").
   */
  keys: string;
}

/**
 * A shortcut, drawn as key caps. A chord with a modifier renders both
 * platforms' labels in one box, and the `mac:` variant decides which is
 * visible. So the server and the client render the same markup, and the box
 * is as wide as the wider label on both platforms, so nothing shifts when the
 * platform is known.
 */
export function Kbd({ keys, className, ...props }: KbdProps) {
  return (
    <span className={cn("inline-flex items-center gap-1", className)} {...props}>
      {keys.split(" ").map((step, index) => {
        const tokens = step.split("+");
        const mac = tokens.map((token) => label(token, "mac")).join("");
        const other = tokens.map((token) => label(token, "other")).join(" ");
        if (mac === other) {
          return (
            <kbd key={index} className={BOX}>
              {mac}
            </kbd>
          );
        }
        // visibility, not display: the hidden label keeps its width in the
        // grid cell, and is left out of the accessibility tree.
        return (
          <kbd key={index} className={BOX}>
            <span className="invisible [grid-area:1/1] mac:visible">{mac}</span>
            <span className="[grid-area:1/1] mac:invisible">{other}</span>
          </kbd>
        );
      })}
    </span>
  );
}
