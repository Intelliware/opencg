import type { Meta, StoryObj } from "@storybook/react";
import type { ConceptKind } from "@opencg/shared";

import { ConceptOverview } from "./ConceptOverview";

const kind = (id: string, name: string): ConceptKind => ({
  kind_id: id, tenant: "default", name, aliases: [], origin: "induced", state: "confirmed",
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z",
});

export default { title: "Ontology/ConceptOverview", component: ConceptOverview } satisfies Meta<typeof ConceptOverview>;
type Story = StoryObj<typeof ConceptOverview>;

export const Default: Story = {
  args: {
    description: "Canada's real-time person-to-person transfer service.",
    aliases: ["e-Transfer", "INTERAC e-Transfer"],
    trail: [kind("product", "Product"), kind("rail", "Payment rail")],
  },
};
export const Unkinded: Story = { args: { description: "A concept with no kind assigned.", aliases: [], trail: [] } };
/** A public reader sees the name and description only. */
export const PartialView: Story = { args: { aliases: [], trail: [] } };
export const LongNames: Story = {
  args: {
    description: "An unusually long definition ".repeat(12),
    aliases: ["A very long alias that wraps across several lines at phone width", "Another long alias"],
    trail: [kind("a", "An extremely long top-level kind name"), kind("b", "A similarly long child kind name")],
  },
  decorators: [(Story) => <div style={{ width: 340 }}><Story /></div>],
};
