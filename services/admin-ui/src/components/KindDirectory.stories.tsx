import type { Meta, StoryObj } from "@storybook/react";
import type { ConceptKind } from "@opencg/shared";

import { KindDirectory } from "./KindDirectory";

const kind = (id: string, name: string, over: Partial<ConceptKind> = {}): ConceptKind => ({
  kind_id: id, tenant: "default", name, aliases: [], origin: "induced", state: "confirmed",
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", ...over,
});

export default { title: "Ontology/KindDirectory", component: KindDirectory } satisfies Meta<typeof KindDirectory>;
type Story = StoryObj<typeof KindDirectory>;

export const Default: Story = {
  args: {
    kinds: [
      kind("product", "Product", { definition: "Something the bank sells or operates." }),
      kind("rail", "Payment rail", { definition: "A network that moves money between accounts." }),
      kind("code", "Code"),
    ],
  },
};
export const Empty: Story = { args: { kinds: [] } };
export const Candidate: Story = {
  args: { kinds: [kind("reg", "Regulatory control", { state: "candidate", definition: "A rule the bank must evidence." })] },
};
