import type { Meta, StoryObj } from "@storybook/react";

import { EXPLANATIONS } from "./fixtures-sandbox";
import { SelectionReason } from "./SelectionReason";

const meta: Meta<typeof SelectionReason> = { title: "Admin/SelectionReason", component: SelectionReason, args: { explanation: EXPLANATIONS.bothLegs } };
export default meta;
type Story = StoryObj<typeof SelectionReason>;

export const BothLegs: Story = {};
export const MeaningOnly: Story = { args: { explanation: EXPLANATIONS.denseOnly } };
export const KeywordsOnly: Story = { args: { explanation: EXPLANATIONS.keywordOnly } };
export const Reranked: Story = { args: { explanation: EXPLANATIONS.reranked } };
export const ReplacedSuperseded: Story = { args: { explanation: EXPLANATIONS.superseded } };
