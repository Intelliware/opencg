import type { Meta, StoryObj } from "@storybook/react";

import { ModeBanner } from "./ModeBanner";

const meta: Meta<typeof ModeBanner> = {
  title: "Admin/ModeBanner",
  component: ModeBanner,
  decorators: [
    (Story) => (
      <div className="max-w-3xl">
        <Story />
      </div>
    ),
  ],
};
export default meta;

type Story = StoryObj<typeof ModeBanner>;

/** One line at desktop width. Activate "Why?" for the rest. */
export const Default: Story = {};

/** At 360 px the lead wraps rather than truncating. */
export const Phone: Story = {
  decorators: [
    (Story) => (
      <div className="w-[328px]">
        <Story />
      </div>
    ),
  ],
};
