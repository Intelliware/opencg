import type { Meta, StoryObj } from "@storybook/react";
import { ScrollText } from "lucide-react";

import { EmptyState } from "./EmptyState";
import { Button } from "@/components/ui/button";

const meta: Meta<typeof EmptyState> = {
  title: "Admin/EmptyState",
  component: EmptyState,
  decorators: [(Story) => <div className="max-w-3xl"><Story /></div>],
};
export default meta;

type Story = StoryObj<typeof EmptyState>;

export const Default: Story = {
  args: { title: "No queries yet", description: "Queries appear here once an AI tool asks openCG for context." },
};

/** The queries page's empty state: ingest something, then connect a tool. */
export const WithAction: Story = {
  args: {
    ...Default.args,
    icon: ScrollText,
    children: (
      <>
        <Button asChild>
          <a href="/ingestion#run-now">Ingest a repository</a>
        </Button>
        <Button variant="outline" asChild>
          <a href="/help#connect">Connect an AI tool</a>
        </Button>
      </>
    ),
  },
};

export const LongText: Story = {
  args: {
    ...WithAction.args,
    description:
      "Every retrieval an AI tool makes through the MCP server is audited and listed here, with the principal, the tool, the tokens it used and the context it was given. Ingest a repository first so there is something to retrieve, then connect a tool from the help page.",
  },
};
