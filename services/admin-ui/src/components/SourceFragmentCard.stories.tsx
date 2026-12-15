import type { Meta, StoryObj } from "@storybook/react";

import { EXPLANATIONS, FRAGMENT } from "./fixtures-sandbox";
import { SourceFragmentCard } from "./SourceFragmentCard";

const meta: Meta<typeof SourceFragmentCard> = {
  title: "Admin/SourceFragmentCard",
  component: SourceFragmentCard,
  args: { fragment: FRAGMENT, cited: true, auditId: 42 },
  decorators: [(Story) => <ul className="max-w-md"><Story /></ul>],
};
export default meta;
type Story = StoryObj<typeof SourceFragmentCard>;

export const Cited: Story = {};
export const Unused: Story = { args: { cited: false } };
export const Highlighted: Story = { args: { highlighted: true } };
export const LongUri: Story = {
  args: { fragment: { ...FRAGMENT, source_uri: "git://example/a/very/long/path/that/keeps/going/and/going/and/going/handbook/onboarding.md" } },
};
export const WithReason: Story = { args: { reason: EXPLANATIONS.bothLegs, onSelect: () => {} } };
