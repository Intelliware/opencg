import type { Meta, StoryObj } from "@storybook/react";

import { PageHeader } from "./PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

const meta: Meta<typeof PageHeader> = {
  title: "Admin/PageHeader",
  component: PageHeader,
  decorators: [(Story) => <div className="max-w-5xl"><Story /></div>],
};
export default meta;

type Story = StoryObj<typeof PageHeader>;

/** A list page: title and one line about it. */
export const ListPage: Story = {
  args: { title: "Entities", description: "1,524 matching · showing 50 (offset 0)" },
};

/** A detail page: where you are, the record's title, and its badge. */
export const DetailPage: Story = {
  args: {
    title: "Audit #42",
    breadcrumbs: [{ label: "Queries", href: "/queries" }, { label: "Audit #42" }],
    actions: <Badge variant="secondary" className="text-success-fg">OK</Badge>,
  },
};

/** A long entity title wraps, is clamped to two lines, and always reserves two. */
export const LongTitle: Story = {
  args: {
    title: "services/pipeline/src/opencg_pipeline/retrieval/assemble_context_with_token_budget_and_policy_filters.py#symbol=assemble_context",
    titleText: "services/pipeline/src/opencg_pipeline/retrieval/assemble_context_with_token_budget_and_policy_filters.py#symbol=assemble_context",
    clampTitle: true,
    description: "git · internal",
    breadcrumbs: [{ label: "Entities", href: "/entities" }, { label: "assemble_context" }],
  },
};

/** Page-wide controls sit at the right and wrap below on a phone. */
export const WithActions: Story = {
  args: {
    title: "Ingestion",
    description: "Connectors configured in this deploy.",
    actions: <Button size="sm">Run now</Button>,
  },
};
