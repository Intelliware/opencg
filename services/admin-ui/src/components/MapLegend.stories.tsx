import type { Meta, StoryObj } from "@storybook/react";
import { MapLegend } from "./MapLegend";

export default {
  title: "Graph/MapLegend",
  component: MapLegend,
} satisfies Meta<typeof MapLegend>;

type Story = StoryObj<typeof MapLegend>;

export const Default: Story = {};
export const Phone360: Story = {
  decorators: [(Story) => <div style={{ width: 360 }}><Story /></div>],
};
