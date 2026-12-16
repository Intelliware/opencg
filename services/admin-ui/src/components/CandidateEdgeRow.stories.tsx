import type { Meta, StoryObj } from "@storybook/react";
import { CandidateEdgeRow } from "./CandidateEdgeRow";
import { AML_MANUAL, KYC_PROCEDURES, VOCABULARY, candidate, evidence } from "./fixtures-candidates";

const actions = { onToggle: () => {}, onPromote: () => {}, onReject: () => {}, onEditType: () => {}, onOpenConcept: () => {} };

export default {
  title: "Graph/CandidateEdgeRow",
  component: CandidateEdgeRow,
  decorators: [
    (Story, { parameters }) => (
      <ul className="max-w-4xl" style={parameters.width ? { width: parameters.width } : undefined}>
        <Story />
      </ul>
    ),
  ],
  args: { edge: candidate("e1"), typeDescription: VOCABULARY[0].description, current: true, ...actions },
} satisfies Meta<typeof CandidateEdgeRow>;

type Story = StoryObj<typeof CandidateEdgeRow>;

export const Default: Story = {};
export const Selected: Story = { args: { selected: true } };
export const NoPassage: Story = { args: { edge: candidate("e1", { evidence: [evidence(1, AML_MANUAL, { heading_path: null })] }) } };
export const SeveralSources: Story = {
  args: {
    edge: candidate("e1", {
      evidence: [evidence(1, AML_MANUAL, { span: "Thresholds follow the policy." }), evidence(2, KYC_PROCEDURES), evidence(3, ["d-ops", "Operations runbook"])],
    }),
  },
};
export const NoDescriptions: Story = {
  args: { edge: candidate("e1", { from_concept_description: null, to_concept_description: null }), typeDescription: null },
};
export const ConfidenceHidden: Story = { args: { showConfidence: false } };
export const Failed: Story = { args: { selected: true, error: "Couldn't promote this relationship (HTTP 409)." } };
export const Reader: Story = { args: { onToggle: undefined, onPromote: undefined, onReject: undefined, onEditType: undefined } };
export const Phone390: Story = {
  parameters: { width: 390 },
};
export const Phone360: Story = {
  args: {
    edge: candidate("e1", {
      from_concept_name: "Cross-border correspondent banking due diligence",
      to_concept_name: "Enhanced due diligence for politically exposed persons",
    }),
  },
  parameters: { width: 360 },
};
