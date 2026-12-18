import type { Meta, StoryObj } from "@storybook/react";
import type { LineageRow } from "@opencg/shared";

import { LineageTrail } from "./LineageTrail";

function row(id: number, activity: LineageRow["activity"], extra: Partial<LineageRow> = {}): LineageRow {
  return {
    provenance_id: id, target_kind: "concept", target_id: "c1", activity, activity_id: `a${id}`, agent: "alice",
    detail: {}, at: "2026-12-04T10:00:00Z", backfilled: false, inputs: [], ...extra,
  };
}
const doc = (n: string) => ({
  role: "derived_from" as const, entity_id: `chunk-${n}`, parent_entity_id: "d1", title: "etransfer-runbook.md",
  source_uri: "payments/etransfer-runbook.md", source_revision: "a1b2c3d4e5f6", classification: "internal",
});

export default { title: "Ontology/LineageTrail", component: LineageTrail } satisfies Meta<typeof LineageTrail>;
type Story = StoryObj<typeof LineageTrail>;

export const Extraction: Story = {
  args: { rows: [row(3, "edit", { at: "2026-12-09T09:00:00Z" }), row(2, "classification", { at: "2026-12-05T09:00:00Z" }), row(1, "extraction", { inputs: [doc("1")], detail: { model: "ollama/gemma4:31b", prompt_version: "v3" } })] },
};
export const FoldedMentions: Story = {
  args: { rows: [row(3, "extraction", { inputs: [doc("3")] }), row(2, "extraction", { inputs: [doc("2")] }), row(1, "extraction", { inputs: [doc("1")] })] },
};
export const Induction: Story = {
  args: {
    rows: [row(1, "kind_induction", { target_kind: "kind", inputs: ["a", "b", "c", "d", "e"].map((n) => ({ role: "used" as const, entity_id: n, title: `Sample document ${n}`, source_uri: `docs/${n}.md` })) })],
  },
};
export const MergeNesting: Story = {
  args: {
    rows: [
      row(9, "merge", { inputs: [{ role: "derived_from", element_kind: "concept", element_id: "old" }], detail: { absorbed_name: "e-Transfer" } }),
      row(4, "extraction", { target_id: "old", via: { element_kind: "concept", element_id: "old" }, inputs: [doc("4")] }),
    ],
  },
};
export const BackfilledRow: Story = { args: { rows: [row(1, "backfill", { backfilled: true, inputs: [doc("1")] })] } };
export const MoreThanTwentyItems: Story = {
  args: { rows: Array.from({ length: 26 }, (_, i) => row(i + 1, i % 2 ? "edit" : "classification", { at: `2026-12-${String(20 - (i % 19)).padStart(2, "0")}T09:00:00Z` })) },
};
export const Empty: Story = { args: { rows: [] } };
