import type { Meta, StoryObj } from "@storybook/react";

import { PageHeader } from "./PageHeader";
import { PageSkeleton } from "./PageSkeleton";

const meta: Meta<typeof PageSkeleton> = {
  title: "Admin/PageSkeleton",
  component: PageSkeleton,
  decorators: [(Story) => <div className="max-w-5xl"><Story /></div>],
};
export default meta;

type Story = StoryObj<typeof PageSkeleton>;

/** A list page loading: its real header, then rows. */
export const Table: Story = {
  render: () => (
    <>
      <PageHeader title="Queries" description="Most recent audited retrievals from the pipeline." />
      <PageSkeleton variant="table" rows={6} filters={false} />
    </>
  ),
};

/** The graph map loading, at the canvas's final height. */
export const Canvas: Story = {
  render: () => (
    <>
      <PageHeader title="Knowledge graph" description="Concepts and the relationships between them." />
      <PageSkeleton variant="canvas" />
    </>
  ),
};

/** An audit record loading: its title never wraps, so the slot is one line. */
export const AuditDetail: Story = {
  render: () => (
    <>
      <PageSkeleton variant="header" parent={{ label: "Queries", href: "/queries" }} titleLines={1} />
      <PageSkeleton variant="detail" />
    </>
  ),
};

/** A detail page loading: the parent crumb and a two-line title slot, then the body. */
export const Detail: Story = {
  render: () => (
    <>
      <PageSkeleton variant="header" parent={{ label: "Entities", href: "/entities" }} />
      <PageSkeleton variant="detail" />
    </>
  ),
};
