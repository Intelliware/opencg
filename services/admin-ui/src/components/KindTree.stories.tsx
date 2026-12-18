import type { Meta, StoryObj } from "@storybook/react";
import type { ConceptKind } from "@opencg/shared";

import { kindTree } from "@/lib/ontology";

import { KindTree } from "./KindTree";

function kind(id: string, name: string, parent: string | null = null, state: ConceptKind["state"] = "confirmed"): ConceptKind {
  return { kind_id: id, tenant: "default", name, aliases: [], parent_kind_id: parent, origin: "induced", state, created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z" };
}

const kinds = [
  kind("product", "Product"),
  kind("card", "Card", "product"),
  kind("rail", "Payment rail", "product"),
  kind("wire", "Wire", "rail"),
  kind("code", "Code"),
  kind("reg", "Regulatory control", null, "candidate"),
];

const deep = Array.from({ length: 7 }, (_, i) => kind(`d${i}`, `Level ${i + 1} kind with a longer name`, i ? `d${i - 1}` : null));

export default {
  title: "Ontology/KindTree",
  component: KindTree,
  decorators: [(Story) => <div style={{ width: 260 }}><Story /></div>],
} satisfies Meta<typeof KindTree>;
type Story = StoryObj<typeof KindTree>;

export const Default: Story = { args: { tree: kindTree(kinds), selectedKindId: "wire" } };
export const Empty: Story = { args: { tree: [] } };
export const Candidate: Story = { args: { tree: kindTree(kinds), selectedKindId: "reg" } };
export const UnkindedSelected: Story = { args: { tree: kindTree(kinds), unkindedSelected: true } };
export const DeepTree: Story = { args: { tree: kindTree(deep), selectedKindId: "d6" } };
/** At phone width the tree sits in a sheet and takes the full width. */
export const PhoneSheet: Story = {
  args: { tree: kindTree(kinds), selectedKindId: "card" },
  decorators: [(Story) => <div style={{ width: 320, padding: 16 }}><Story /></div>],
  parameters: { viewport: { defaultViewport: "mobile1" } },
};
