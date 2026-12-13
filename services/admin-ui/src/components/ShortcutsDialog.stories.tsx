import type { Meta, StoryObj } from "@storybook/react";
import { type ReactNode, useEffect } from "react";

import { ShortcutsDialog } from "./ShortcutsDialog";
import { writeSingleKeysOn } from "@/lib/shortcuts";

/**
 * Applies a single-key setting for the story, and puts the default back. The
 * dialog subscribes to the setting, so it re-renders once this has run.
 */
function WithSingleKeys({ on, children }: { on: boolean; children: ReactNode }) {
  useEffect(() => {
    writeSingleKeysOn(on);
    return () => writeSingleKeysOn(true);
  }, [on]);
  return <>{children}</>;
}

const meta: Meta<typeof ShortcutsDialog> = {
  title: "Admin/ShortcutsDialog",
  component: ShortcutsDialog,
  parameters: { layout: "fullscreen" },
  decorators: [
    (Story) => (
      <div className="min-h-[720px]">
        <Story />
      </div>
    ),
  ],
  args: { open: true, onOpenChange: () => {} },
};
export default meta;

type Story = StoryObj<typeof ShortcutsDialog>;

/** Every shortcut in the map, with single-key shortcuts on. */
export const Default: Story = {
  decorators: [
    (Story) => (
      <WithSingleKeys on>
        <Story />
      </WithSingleKeys>
    ),
  ],
};

/** Turned off: the character-key shortcuts are dimmed; the palette chord and Esc are not. */
export const SingleKeysOff: Story = {
  decorators: [
    (Story) => (
      <WithSingleKeys on={false}>
        <Story />
      </WithSingleKeys>
    ),
  ],
};
