import type { Meta, StoryObj } from "@storybook/react";

import { ErrorState } from "./ErrorState";
import { OverviewCard } from "./OverviewCard";

const meta: Meta<typeof OverviewCard> = {
  title: "Admin/OverviewCard",
  component: OverviewCard,
  decorators: [(Story) => <div className="max-w-md"><Story /></div>],
};
export default meta;

type Story = StoryObj<typeof OverviewCard>;

const failure = (
  <ErrorState variant="card" title="Couldn't load" description="Ingestion didn't answer." />
);

const statBody = <div className="text-2xl font-semibold tabular-nums">7,573</div>;
const panelBody = <p className="text-sm">Panel content, at most five rows.</p>;

export const StatLoaded: Story = {
  args: { title: "Entities", href: "/entities", caption: "Documents and their chunks", size: "stat", children: statBody },
};
export const StatLoading: Story = { args: { ...StatLoaded.args, state: "loading", children: undefined } };
export const StatEmpty: Story = {
  args: { ...StatLoaded.args, state: "empty", empty: <span className="text-2xl font-semibold">0</span> },
};
export const StatError: Story = { args: { ...StatLoaded.args, state: "error", error: failure } };

export const PanelLoaded: Story = {
  args: { title: "Recent queries", href: "/queries", caption: "Newest first", size: "panel", children: panelBody },
};
export const PanelLoading: Story = { args: { ...PanelLoaded.args, state: "loading", children: undefined } };
export const PanelEmpty: Story = {
  args: { ...PanelLoaded.args, state: "empty", empty: "No questions yet" },
};
export const PanelError: Story = { args: { ...PanelLoaded.args, state: "error", error: failure } };
