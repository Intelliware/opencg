import type { Decorator, Meta, StoryObj } from "@storybook/react";
import { type ReactNode, useEffect } from "react";

import { Kbd } from "./Kbd";

/** Sets <html data-platform> the way layout.tsx's inline script does. */
function platform(value: "mac" | "other"): Decorator {
  function Platform({ children }: { children: ReactNode }) {
    useEffect(() => {
      const root = document.documentElement;
      const previous = root.getAttribute("data-platform");
      root.setAttribute("data-platform", value);
      return () => {
        if (previous === null) root.removeAttribute("data-platform");
        else root.setAttribute("data-platform", previous);
      };
    }, []);
    return <>{children}</>;
  }
  const decorator: Decorator = (Story) => (
    <Platform>
      <Story />
    </Platform>
  );
  return decorator;
}

function All() {
  return (
    <dl className="grid grid-cols-[auto_1fr] items-center gap-x-6 gap-y-3 text-sm">
      {[
        ["mod+k", "Open the command palette"],
        ["g e", "Go to Entities"],
        ["/", "Focus the page's search field"],
        ["[", "Collapse or expand the sidebar"],
        ["?", "Show keyboard shortcuts"],
        ["esc", "Close the open overlay"],
      ].map(([keys, description]) => (
        <div key={keys} className="contents">
          <dt>
            <Kbd keys={keys} />
          </dt>
          <dd className="text-fg-muted">{description}</dd>
        </div>
      ))}
    </dl>
  );
}

const meta: Meta<typeof Kbd> = {
  title: "Admin/Kbd",
  component: Kbd,
};
export default meta;

type Story = StoryObj<typeof Kbd>;

/** On macOS: ⌘K. The other label is still in the box, keeping its width. */
export const Mac: Story = { render: () => <All />, decorators: [platform("mac")] };

/** Elsewhere: Ctrl K, in a box of the same width. */
export const Other: Story = { render: () => <All />, decorators: [platform("other")] };

/** A two-step sequence draws one cap per key. */
export const Sequence: Story = { args: { keys: "g v" } };
