import type { Meta, StoryObj } from "@storybook/react";

import { KindReviewRow } from "./KindReviewRow";
import { fixtureKind } from "./ontology-kind-fixtures";

const noop = () => {};
const examples = [
  { concept_id: "c1", name: "ACH" },
  { concept_id: "c2", name: "Interac e-Transfer" },
  { concept_id: "c3", name: "Lynx" },
];
const aliases = [
  { label_id: "l1", value: "Settlement network" },
  { label_id: "l2", value: "Money rail" },
];
const writer = {
  onConfirm: noop,
  onReject: noop,
  onRename: noop,
  onEditDefinition: noop,
  onChangeParent: noop,
  onMerge: noop,
  onPromoteAlias: noop,
  onRejectAlias: noop,
};
const candidate = fixtureKind("rail", "Payment rail", null, "candidate", {
  definition: "A network over which money moves between institutions.",
});

export default {
  title: "Ontology/KindReviewRow",
  component: KindReviewRow,
  decorators: [(Story) => <div style={{ width: 560 }}><Story /></div>],
} satisfies Meta<typeof KindReviewRow>;
type Story = StoryObj<typeof KindReviewRow>;

export const WriterCandidateWithAliases: Story = {
  args: { kind: { ...candidate, candidate_aliases: aliases }, examples, ...writer },
};
export const WriterCandidateNoAliases: Story = {
  args: { kind: { ...candidate, candidate_aliases: [] }, examples, ...writer },
};
export const WriterConfirmed: Story = {
  args: { kind: { ...candidate, state: "confirmed", candidate_aliases: aliases }, examples, ...writer },
};
/** A reader's response has no `candidate_aliases`, so the section is absent. */
export const Reader: Story = { args: { kind: candidate, examples } };
export const NoExamples: Story = { args: { kind: candidate } };
export const Busy: Story = { args: { kind: { ...candidate, candidate_aliases: aliases }, examples, busy: true, ...writer } };
export const LongNames: Story = {
  args: {
    kind: fixtureKind("long", "Interbank real-time gross settlement and clearing infrastructure for high-value payments", null, "candidate", {
      definition: "A very long definition ".repeat(12),
      candidate_aliases: [{ label_id: "l9", value: "Wholesale payment settlement and clearing infrastructure alias" }],
    }),
    examples: examples.map((e) => ({ ...e, name: `${e.name} with a considerably longer display name` })),
    ...writer,
  },
};
