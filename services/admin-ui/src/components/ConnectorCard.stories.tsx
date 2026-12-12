import type { Meta, StoryObj } from "@storybook/react";
import { ConnectorCard } from "./ConnectorCard";

const meta: Meta<typeof ConnectorCard> = {
  title: "Admin/ConnectorCard",
  component: ConnectorCard,
};
export default meta;

type Story = StoryObj<typeof ConnectorCard>;

export const Supported: Story = {
  args: {
    connector: { name: "git", supported: true },
    lastRunSummary: "succeeded · 333 files / 2168 chunks · 14m ago",
  },
};

export const SupportedNoRuns: Story = {
  args: { connector: { name: "git", supported: true } },
};

export const Deferred: Story = {
  args: {
    connector: {
      name: "confluence",
      supported: false,
      reason: "deferred: ships with add-confluence-connector",
    },
  },
};

const handbook = {
  name: "handbook",
  classification: "internal",
  every_minutes: 60,
  last_run_at: "2026-12-10T12:00:00Z",
  next_run_at: "2026-12-10T13:00:00Z",
};

export const HealthySources: Story = {
  args: {
    connector: {
      name: "git",
      supported: true,
      sources: [
        { ...handbook, status: "scheduled", last_status: "succeeded", error_count: 0 },
        {
          name: "policies",
          classification: "confidential:legal",
          every_minutes: null,
          status: "manual",
          last_run_at: "2026-12-09T08:30:00Z",
          last_status: "succeeded",
          error_count: 0,
        },
      ],
    },
  },
};

export const RetryingSource: Story = {
  args: {
    connector: {
      name: "git",
      supported: true,
      sources: [
        {
          ...handbook,
          status: "retrying",
          last_status: "failed",
          last_error: "git clone of <options.repo_url> timed out",
          next_run_at: "2026-12-10T12:01:00Z",
          error_count: 1,
        },
      ],
    },
  },
};

export const FailedSource: Story = {
  args: {
    connector: {
      name: "git",
      supported: true,
      sources: [
        {
          ...handbook,
          status: "failed",
          last_status: "failed",
          last_error: "repository host resolves to a non-public address",
          error_count: 3,
          embed_errors: 2,
        },
      ],
    },
  },
};

export const Empty: Story = SupportedNoRuns;
export const Error: Story = Deferred;
