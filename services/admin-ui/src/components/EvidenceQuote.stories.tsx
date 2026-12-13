import type { Meta, StoryObj } from "@storybook/react";
import type { EvidenceRef } from "@opencg/shared";
import { EvidenceQuote } from "./EvidenceQuote";

const source = (n: number, extra: Partial<EvidenceRef> = {}): EvidenceRef => ({
  entity_id: `chunk-${n}`,
  title: `Wire fraud review procedure (chunk ${n})`,
  document_id: `doc-${n}`,
  document_title: n === 1 ? "Wire fraud review procedure" : `Payments runbook ${n}`,
  source_uri: `git://payments/procedures/doc-${n}.md#chunk=${n}`,
  heading_path: "Monitoring > Thresholds",
  span: null,
  ...extra,
});

export default {
  title: "Graph/EvidenceQuote",
  component: EvidenceQuote,
  decorators: [(Story) => <div className="max-w-md"><Story /></div>],
} satisfies Meta<typeof EvidenceQuote>;

type Story = StoryObj<typeof EvidenceQuote>;

export const WithSpan: Story = {
  args: { evidence: [source(1, { span: "Outgoing wires of CAD 50,000 or more go to manual fraud review." })] },
};
export const NoSpan: Story = { args: { evidence: [source(1, { heading_path: null })] } };
export const LongSpan: Story = {
  args: {
    evidence: [
      source(1, {
        span:
          "Outgoing wires of CAD 50,000 or more go to manual fraud review before release. The review needs two approvers from the fraud operations team, one of whom must be a team lead. For destinations on the high-risk country list the threshold drops to CAD 10,000, and the review must be completed within two business hours.",
      }),
    ],
  },
};
export const SeveralSources: Story = {
  args: {
    evidence: [source(1, { span: "Wires above the threshold need two approvers." }), source(2), source(3), source(4), source(5)],
  },
};
