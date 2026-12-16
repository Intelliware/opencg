import type { Meta, StoryObj } from "@storybook/react";
import { SearchUsage } from "./SearchUsage";

const meta: Meta<typeof SearchUsage> = {
  title: "Admin/SearchUsage",
  component: SearchUsage,
};
export default meta;

type Story = StoryObj<typeof SearchUsage>;

const base = { model: "nomic-embed-text", provider: "ollama", tokensIn: 9 };

export const Priced: Story = { args: { ...base, costUsd: 0.0000018 } };

export const Free: Story = { args: { ...base, costUsd: 0 } };

export const Unpriced: Story = { args: { ...base, model: "my-private-embedder", costUsd: null } };

export const NotRecorded: Story = { args: base };
