import type { Meta, StoryObj } from "@storybook/react";

import { AGENT_FRAGMENTS, AGENT_GRAPH } from "./fixtures-agent";
import { NavigationPath } from "./NavigationPath";

const meta: Meta<typeof NavigationPath> = { title: "Admin/NavigationPath", component: NavigationPath, args: { graph: AGENT_GRAPH, fragments: AGENT_FRAGMENTS } };
export default meta;
type Story = StoryObj<typeof NavigationPath>;

/** Five visits: two sources, then three concept visits with the wire concept revisited. */
export const FiveVisits: Story = {};
export const NodeHighlighted: Story = { args: { highlightedLabel: "N2" } };
export const NoVisits: Story = { args: { graph: { nodes: [], edges: [], omitted_nodes: 0, omitted_edges: 0, path: [] } } };
