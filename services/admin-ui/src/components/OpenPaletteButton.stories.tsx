import type { Meta, StoryObj } from "@storybook/react";

import { OpenPaletteButton } from "./OpenPaletteButton";

const meta: Meta<typeof OpenPaletteButton> = {
  title: "Admin/OpenPaletteButton",
  component: OpenPaletteButton,
};
export default meta;

type Story = StoryObj<typeof OpenPaletteButton>;

/** Inside the shell it opens the command palette; here it does nothing. */
export const Default: Story = {};
