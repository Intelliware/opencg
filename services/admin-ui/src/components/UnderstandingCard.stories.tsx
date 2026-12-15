import type { Meta, StoryObj } from "@storybook/react";
import { UnderstandingCard } from "./UnderstandingCard";

const meta: Meta<typeof UnderstandingCard> = {
  title: "Admin/UnderstandingCard",
  component: UnderstandingCard,
};
export default meta;

type Story = StoryObj<typeof UnderstandingCard>;

const understanding =
  "A whistleblowing policy that tells all employees how to report suspected wrongdoing " +
  "in confidence, through their manager, Compliance or the anonymous hotline. It says who " +
  "receives reports, that they are acknowledged within two business days and escalated to " +
  "the Audit Committee when they involve executives, and that retaliation is a disciplinary " +
  "offence. It relies on the Code of Conduct and the Fraud Policy.";

const meta_ = {
  model: "gemma4:31b",
  prompt_version: "understanding-v1",
  generated_at: "2026-12-11T09:00:00Z",
  input_truncated: false,
  clipped: false,
};

const onRate = async (score: number) => ({
  quality_score: score,
  quality_rating_count: 1,
  my_rating: { score, comment: null, created_at: new Date().toISOString() },
});

export const NoUnderstanding: Story = { args: { understanding: null } };

export const LastAttemptFailed: Story = {
  args: { understanding: null, meta: { last_error: "timeout" } },
};

export const Unrated: Story = { args: { understanding, meta: meta_, onRate } };

export const Provisional: Story = {
  args: { ...Unrated.args, qualityScore: 3.5, ratingCount: 2 },
};

export const Rated: Story = {
  args: { ...Unrated.args, qualityScore: 4.2, ratingCount: 5 },
};

export const MyRatingSet: Story = {
  args: {
    ...Rated.args,
    myRating: {
      score: 4,
      comment: "Good, but it misses the two-day acknowledgement.",
      created_at: "2026-12-11T10:00:00Z",
    },
  },
};

export const FirstPartOnly: Story = {
  args: { ...Rated.args, meta: { ...meta_, input_truncated: true } },
};

export const Error: Story = {
  args: {
    ...Rated.args,
    onRate: async () => "Save failed (403): you don't have permission to rate this",
    initialError: "Save failed (403): you don't have permission to rate this",
  },
};
