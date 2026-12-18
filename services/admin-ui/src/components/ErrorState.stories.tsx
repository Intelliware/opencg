import type { ReactNode } from "react";
import type { Meta, StoryObj } from "@storybook/react";

import { ErrorState } from "./ErrorState";
import { Button } from "@/components/ui/button";

const meta: Meta<typeof ErrorState> = {
  title: "Admin/ErrorState",
  component: ErrorState,
};
export default meta;

type Story = StoryObj<typeof ErrorState>;

/** The error boundary, with the server's digest to quote. */
export const Default: Story = {
  args: {
    title: "Couldn't load this page",
    description: "Something went wrong while loading it. Try again, or check whether the services are answering.",
    reference: "2614399412",
  },
};

/** With its way out: Retry, and the service status page. */
export const WithAction: Story = {
  args: {
    ...Default.args,
    children: (
      <>
        <Button>Retry</Button>
        <Button variant="outline" asChild>
          <a href="/help">Check service status</a>
        </Button>
      </>
    ),
  },
};

/** A client-side error before its ID exists: the placeholder holds the space. */
export const PendingReference: Story = {
  args: { ...WithAction.args, reference: null },
};

/** The not-found page: nothing failed, so the icon is neutral. */
export const NotFound: Story = {
  args: {
    title: "We couldn't find that page",
    description: "It may have moved, or the record may have been removed.",
    tone: "neutral",
    children: <Button>Overview</Button>,
  },
};

/** A long explanation wraps within the state's width. */
export const LongText: Story = {
  args: {
    ...WithAction.args,
    description:
      "The admin UI asked the pipeline for this page's data and got no answer in time. The pipeline might be restarting, overloaded, or unreachable from the admin UI's network. Retry fetches the data again without reloading the page; the service status page shows which services are answering right now.",
  },
};

const cardFrame = (Story: () => ReactNode) => (
  <div className="h-32 w-72 rounded-xl border bg-card p-4 shadow">
    <Story />
  </div>
);

/** Inside an overview card: ingestion didn't answer. */
export const CardIngestionUnreachable: Story = {
  args: { variant: "card", title: "Couldn't load", description: "Ingestion didn't answer." },
  decorators: [cardFrame],
};

/** Inside an overview card: the pipeline answered with an error. */
export const CardPipelineError: Story = {
  args: { variant: "card", title: "Couldn't load", description: "The pipeline answered with an error." },
  decorators: [cardFrame],
};
