import type { LinkType } from "@opencg/shared";
import type { Meta, StoryObj } from "@storybook/react";

import type { EntityLoader } from "./EntityTargetPicker";
import { LinkEditorDialog } from "./LinkEditorDialog";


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
function choose(root: ParentNode, text: string) {
  const l = Array.from(root.querySelectorAll("label")).find((x) => x.textContent?.includes(text));
  (l?.htmlFor ? (root.querySelector(`[id="${l.htmlFor}"]`) as HTMLElement | null) : (l?.querySelector("input") as HTMLElement | null))?.click();
}

const linkTypes: LinkType[] = [
  { name: "documented_in", description: "Documented in" },
  { name: "implemented_by", description: "Implemented by" },
  { name: "old_type", description: "Retired", deprecated_at: "2026-01-01T00:00:00Z" },
];
const shortlist = [
  { entity_id: "ent-1", title: "Interac e-Transfer limits", source_uri: "https://wiki.example.com/payments/etransfer-limits" },
  { entity_id: "ent-2", title: "limits.py", source_uri: "git://payments/src/limits.py" },
];
const found: EntityLoader = async (id) => ({
  status: "ok",
  entity: { entity_id: id, title: "Wire cut-off times", source_uri: "https://wiki.example.com/payments/wire-cutoffs", classification: "internal" },
});
const missing: EntityLoader = async () => ({ status: "missing" });
const ok = async () => ({ ok: true as const });
const conflict = async () => ({ ok: false as const, status: 409 });

const base = { open: true, onOpenChange: () => {}, mode: "create" as const, linkTypes, shortlist, onSubmit: ok };

export default { title: "Ontology/LinkEditorDialog", component: LinkEditorDialog, parameters: { layout: "fullscreen" } } satisfies Meta<typeof LinkEditorDialog>;
type Story = StoryObj<typeof LinkEditorDialog>;

const body = () => document.body;
const after = async (fn: () => void) => {
  await wait(150);
  fn();
};

export const CreateEntityTarget: Story = {
  args: base,
  play: () => after(() => choose(body(), "Interac e-Transfer limits")),
};
export const CreateIriTarget: Story = {
  args: base,
  play: () =>
    after(() => {
      choose(body(), "External resource");
      setTimeout(() => type(body(), "Web address (https)", "https://example.com/policy"), 50);
    }),
};
export const PastedIdPreview: Story = {
  args: { ...base, loadEntity: found },
  play: () =>
    after(() => {
      type(body(), "Or paste an entity ID", "ent-99");
      setTimeout(() => press(body(), "Preview"), 50);
    }),
};
export const PreviewNotFound: Story = {
  args: { ...base, loadEntity: missing },
  play: () =>
    after(() => {
      type(body(), "Or paste an entity ID", "nope");
      setTimeout(() => press(body(), "Preview"), 50);
    }),
};
export const DuplicateError: Story = {
  args: { ...base, onSubmit: conflict },
  play: () =>
    after(() => {
      choose(body(), "limits.py");
      setTimeout(() => press(body(), "Save"), 50);
    }),
};
