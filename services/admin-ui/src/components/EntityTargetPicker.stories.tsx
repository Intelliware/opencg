import type { Meta, StoryObj } from "@storybook/react";
import { useState } from "react";

import { EntityTargetPicker, type EntityLoader } from "./EntityTargetPicker";


const wait = (ms = 50) => new Promise((r) => setTimeout(r, ms));
function type(root: ParentNode, label: string, value: string) {
  const labelEl = Array.from(root.querySelectorAll("label")).find((l) => l.textContent?.trim() === label);
  const input = (labelEl?.htmlFor ? root.querySelector(`[id="${labelEl.htmlFor}"]`) : null) as HTMLInputElement | null;
  if (!input) return;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}
function press(root: ParentNode, text: string) {
  Array.from(root.querySelectorAll("button")).find((b) => b.textContent?.trim() === text)?.click();
}

const shortlist = [
  { entity_id: "ent-1", title: "Interac e-Transfer limits", source_uri: "https://wiki.example.com/payments/etransfer-limits" },
  { entity_id: "ent-2", title: "limits.py", source_uri: "git://payments/src/limits.py" },
];

const found: EntityLoader = async (id) => ({
  status: "ok",
  entity: { entity_id: id, title: "Wire cut-off times", source_uri: "https://wiki.example.com/payments/wire-cutoffs", classification: "internal" },
});
const missing: EntityLoader = async () => ({ status: "missing" });

function Harness({ loadEntity, initial = null, list = shortlist }: { loadEntity?: EntityLoader; initial?: string | null; list?: typeof shortlist }) {
  const [value, setValue] = useState<string | null>(initial);
  return (
    <div style={{ width: 420 }}>
      <EntityTargetPicker value={value} onChange={setValue} shortlist={list} loadEntity={loadEntity} />
    </div>
  );
}

export default { title: "Ontology/EntityTargetPicker", component: EntityTargetPicker } satisfies Meta<typeof EntityTargetPicker>;
type Story = StoryObj<typeof EntityTargetPicker>;

export const Shortlist: Story = { render: () => <Harness /> };
export const ShortlistSelected: Story = { render: () => <Harness initial="ent-2" /> };
export const NoShortlist: Story = { render: () => <Harness list={[]} /> };
export const PastedIdPreview: Story = {
  render: () => <Harness loadEntity={found} />,
  play: async ({ canvasElement }) => {
    type(canvasElement, "Or paste an entity ID", "ent-99");
    await wait();
    press(canvasElement, "Preview");
  },
};
export const PastedIdMissing: Story = {
  render: () => <Harness loadEntity={missing} />,
  play: async ({ canvasElement }) => {
    type(canvasElement, "Or paste an entity ID", "nope");
    await wait();
    press(canvasElement, "Preview");
  },
};
