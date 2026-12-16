import type { Meta, StoryObj } from "@storybook/react";
import { GraphTabs } from "./GraphTabs";

const Panel = ({ text }: { text: string }) => <p className="text-sm text-fg-muted">{text}</p>;

export default {
  title: "Graph/GraphTabs",
  component: GraphTabs,
} satisfies Meta<typeof GraphTabs>;

type Story = StoryObj<typeof GraphTabs>;

export const Map: Story = { args: { tab: "map", children: <Panel text="The map renders here." /> } };
export const Concepts: Story = { args: { tab: "concepts", children: <Panel text="The concept list renders here." /> } };
export const Candidates: Story = { args: { tab: "candidates", children: <Panel text="Candidate review renders here." /> } };
export const Vocabulary: Story = { args: { tab: "vocabulary", children: <Panel text="The vocabulary renders here." /> } };
/** A view was opened and its server render is on its way. */
export const Pending: Story = { args: { tab: "concepts", pending: true } };
/** The tab list at the narrowest supported width. */
export const Phone360: Story = {
  args: { tab: "candidates", children: <Panel text="Candidate review renders here." /> },
  decorators: [(Story) => <div className="w-[328px]"><Story /></div>],
};
