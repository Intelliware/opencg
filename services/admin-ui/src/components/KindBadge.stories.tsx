import type { Meta, StoryObj } from "@storybook/react";

import { KindBadge } from "./KindBadge";

const kind = { name: "Payment rail", state: "confirmed" as const, origin: "induced" as const };

export default { title: "Ontology/KindBadge", component: KindBadge } satisfies Meta<typeof KindBadge>;
type Story = StoryObj<typeof KindBadge>;

export const Default: Story = { args: { kind } };
export const Candidate: Story = { args: { kind: { ...kind, state: "candidate" } } };
export const WithStateAndOrigin: Story = { args: { kind, showState: "always", showOrigin: true } };
export const LongName: Story = {
  args: { kind: { ...kind, name: "Regulatory reporting obligation under the national payments act" } },
  decorators: [(Story) => <div style={{ width: 240 }}><Story /></div>],
};
