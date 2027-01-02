import type { Meta, StoryObj } from "@storybook/react";

import { OntologyConceptRow } from "./OntologyConceptRow";

const concept = {
  concept_id: "c1", tenant: "default", name: "Interac e-Transfer", state: "confirmed" as const,
  aliases: ["e-Transfer", "INTERAC"], updated_at: "2026-12-01T00:00:00Z",
};

export default { title: "Ontology/OntologyConceptRow", component: OntologyConceptRow } satisfies Meta<typeof OntologyConceptRow>;
type Story = StoryObj<typeof OntologyConceptRow>;

export const Default: Story = { args: { concept } };
export const Candidate: Story = { args: { concept: { ...concept, state: "candidate" } } };
export const NoAliases: Story = { args: { concept: { ...concept, aliases: [] } } };
export const InSearchResults: Story = { args: { concept, kind: { kind_id: "rail", name: "Payment rail" } } };
export const LongName: Story = {
  args: { concept: { ...concept, name: "Real-time rail high-value payment settlement system participant onboarding checklist", aliases: ["RTR HVPS onboarding", "participant checklist", "settlement onboarding", "extra"] } },
  decorators: [(Story) => <div style={{ width: 320 }}><Story /></div>],
};
