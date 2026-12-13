import type { Meta, StoryObj } from "@storybook/react";
import { RatingControl } from "./RatingControl";

const meta: Meta<typeof RatingControl> = {
  title: "Admin/RatingControl",
  component: RatingControl,
};
export default meta;

type Story = StoryObj<typeof RatingControl>;

const save = async () => undefined;

export const Unrated: Story = { args: { onSave: save } };

export const ScorePicked: Story = { args: { onSave: save, initialScore: 2 } };

export const MyRatingSet: Story = {
  args: { onSave: save, myScore: 4, myComment: "Misses the escalation step." },
};

export const ReadOnly: Story = { args: { myScore: 3 } };

export const Error: Story = {
  args: {
    onSave: save,
    initialScore: 3,
    initialError: "Save failed (409): this document has no understanding yet",
  },
};
