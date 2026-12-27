import type { Meta, StoryObj } from "@storybook/react";
import { RankedList } from "./RankedList";

const meta: Meta<typeof RankedList> = {
  title: "Admin/RankedList",
  component: RankedList,
  decorators: [(Story) => <div className="max-w-md"><Story /></div>],
};
export default meta;

type Story = StoryObj<typeof RankedList>;

export const Default: Story = {
  args: {
    title: "Entities by source",
    href: "/entities",
    caption: "Entities you can see",
    items: [
      { label: "git", value: 2365, href: "/entities?source=git" },
      { label: "confluence", value: 412, href: "/entities?source=confluence" },
      { label: "custom-api", value: 88, href: "/entities?source=custom-api" },
    ],
  },
};

/** More than five sources: the top five and how many are left out. */
export const WithMore: Story = {
  args: {
    ...Default.args,
    items: [
      { label: "git", value: 7573, href: "/entities?source=git" },
      { label: "confluence", value: 412, href: "/entities?source=confluence" },
      { label: "sharepoint", value: 260, href: "/entities?source=sharepoint" },
      { label: "jira", value: 120, href: "/entities?source=jira" },
      { label: "custom-api", value: 88, href: "/entities?source=custom-api" },
    ],
    more: "and 3 more sources",
  },
};

export const Empty: Story = {
  args: { ...Default.args, items: [], emptyMessage: "Nothing ingested yet" },
};

export const Loading: Story = { args: { ...Default.args, items: [], loading: true } };

export const ErrorState: Story = {
  args: { ...Default.args, items: [], error: "The pipeline answered with an error." },
};
