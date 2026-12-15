import type { Meta, StoryObj } from "@storybook/react";
import { DescriptionEditor } from "./DescriptionEditor";

const meta: Meta<typeof DescriptionEditor> = {
  title: "Admin/DescriptionEditor",
  component: DescriptionEditor,
};
export default meta;

type Story = StoryObj<typeof DescriptionEditor>;

const summary = "How employees report suspected wrongdoing in confidence, and what happens next.";

export const View: Story = {
  args: { description: summary, source: "front_matter", derived: summary },
};

export const ViewForAdmin: Story = {
  args: { ...View.args, canEdit: true, onSave: async () => undefined },
};

export const Editing: Story = {
  args: { ...ViewForAdmin.args, initialEditing: true },
};

export const EditedWithDerivedText: Story = {
  args: {
    description: "Steps for reporting a concern, including the anonymous hotline.",
    derived: summary,
    source: "edited",
    editedBy: "alice@example.com",
    editedAt: new Date("2026-12-11T10:00:00Z").toISOString(),
    canEdit: true,
    onSave: async () => undefined,
  },
};

export const Empty: Story = {
  args: { description: null, canEdit: true, onSave: async () => undefined },
};

export const Error: Story = {
  args: {
    ...Editing.args,
    initialError: "Save failed (422): description must be at most 300 characters",
  },
};
