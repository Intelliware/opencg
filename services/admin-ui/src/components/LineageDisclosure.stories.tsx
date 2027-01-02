import type { Meta, StoryObj } from "@storybook/react";
import type { LineageRow } from "@opencg/shared";

import { LineageDisclosure } from "./LineageDisclosure";

const row: LineageRow = {
  provenance_id: 1,
  target_kind: "kind_label",
  target_id: "l1",
  activity: "kind_induction",
  activity_id: "run-1",
  agent: "ollama/gemma4:31b@v3",
  detail: {},
  at: "2026-12-04T10:00:00Z",
  backfilled: false,
  inputs: [{ role: "derived_from", entity_id: "e1", title: "etransfer-runbook.md", source_uri: "payments/etransfer-runbook.md" }],
};

export default {
  title: "Ontology/LineageDisclosure",
  component: LineageDisclosure,
  args: { load: async () => [row] },
} satisfies Meta<typeof LineageDisclosure>;
type Story = StoryObj<typeof LineageDisclosure>;

export const Closed: Story = {};
export const Empty: Story = { args: { load: async () => [] } };
export const Fails: Story = { args: { load: async () => Promise.reject(new Error("boom")) } };
