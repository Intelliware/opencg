import type { Meta, StoryObj } from "@storybook/react";

import { gettingStartedSteps } from "@/lib/overview-stats";

import { GettingStarted } from "./GettingStarted";

const meta: Meta<typeof GettingStarted> = {
  title: "Admin/GettingStarted",
  component: GettingStarted,
  decorators: [(Story) => <div className="max-w-3xl"><Story /></div>],
};
export default meta;

type Story = StoryObj<typeof GettingStarted>;

/** Nothing ingested and nothing asked yet. */
export const FreshStack: Story = { args: { steps: gettingStartedSteps(0, 0) } };

export const OneStepDone: Story = { args: { steps: gettingStartedSteps(7573, 0) } };

/** The audit read failed: "Couldn't check", never "Not done". */
export const CouldntCheck: Story = { args: { steps: gettingStartedSteps(7573, null) } };
