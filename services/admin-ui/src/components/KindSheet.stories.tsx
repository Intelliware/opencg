import type { Meta, StoryObj } from "@storybook/react";
import type { ConceptKind } from "@opencg/shared";

import { kindTree } from "@/lib/ontology";

import { KindSheet } from "./KindSheet";
import { KindTree } from "./KindTree";

const T = "2026-12-01T00:00:00Z";
const kind = (id: string, name: string, parent: string | null = null): ConceptKind => ({
  kind_id: id, tenant: "default", name, aliases: [], parent_kind_id: parent, origin: "induced", state: "confirmed", created_at: T, updated_at: T,
});
const tree = kindTree([kind("product", "Product"), kind("rail", "Payment rail", "product"), kind("code", "Code")]);

export default {
  title: "Ontology/KindSheet",
  component: KindSheet,
  parameters: { viewport: { defaultViewport: "mobile1" } },
} satisfies Meta<typeof KindSheet>;
type Story = StoryObj<typeof KindSheet>;

/** The trigger at phone width; activating it opens the tree in a sheet. */
export const Default: Story = {
  args: { label: "Payment rail", children: <KindTree tree={tree} selectedKindId="rail" /> },
};
export const LongName: Story = {
  args: { label: "A kind with a very long name that has to truncate in the button", children: <KindTree tree={tree} /> },
};
