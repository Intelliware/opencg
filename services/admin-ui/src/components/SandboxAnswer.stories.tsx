import type { Meta, StoryObj } from "@storybook/react";

import { EVENTS, FRAGMENT } from "./fixtures-sandbox";
import { SandboxAnswer } from "./SandboxAnswer";

const answer = EVENTS.find((e) => e.event === "answer");
if (answer?.event !== "answer") throw new Error("fixture");

const meta: Meta<typeof SandboxAnswer> = {
  title: "Admin/SandboxAnswer",
  component: SandboxAnswer,
  args: { answer: answer.data, fragments: [FRAGMENT], onCite: () => {}, model: "gemma4:31b", trace: "[]" },
};
export default meta;
type Story = StoryObj<typeof SandboxAnswer>;

/** The `F1` chip is a button; the unknown `F9` is marked and not clickable; the `<b>` stays text. */
export const WithCitations: Story = {};
export const Abstained: Story = {
  args: { answer: { text: "The sources don’t say.", citations: [], unknown_citations: [], unused: [], abstained: true } },
};
