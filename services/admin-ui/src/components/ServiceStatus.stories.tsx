import type { Meta, StoryObj } from "@storybook/react";

import { ServiceStatus } from "./ServiceStatus";

const meta: Meta<typeof ServiceStatus> = {
  title: "Admin/ServiceStatus",
  component: ServiceStatus,
  decorators: [(Story) => <div className="max-w-xl"><Story /></div>],
};
export default meta;

type Story = StoryObj<typeof ServiceStatus>;

const pipeline = { name: "Pipeline", role: "Retrieval, the catalogue and the knowledge graph" };
const ingestion = { name: "Ingestion", role: "Connectors and ingestion runs" };

export const Answering: Story = {
  args: { services: [{ ...pipeline, state: "answering" }, { ...ingestion, state: "answering" }] },
};

/** Ingestion stopped while the pipeline still answers. */
export const NotAnswering: Story = {
  args: { services: [{ ...pipeline, state: "answering" }, { ...ingestion, state: "not-answering" }] },
};

export const Unknown: Story = {
  args: { services: [{ ...pipeline, state: "unknown" }, { ...ingestion, state: "unknown" }] },
};
