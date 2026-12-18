import type { Meta, StoryObj } from "@storybook/react";

import { ActivityList, type ActivityItem } from "./ActivityList";

const meta: Meta<typeof ActivityList> = {
  title: "Admin/ActivityList",
  component: ActivityList,
  decorators: [(Story) => <div className="max-w-xl"><Story /></div>],
};
export default meta;

type Story = StoryObj<typeof ActivityList>;

const query = (id: number, ago: string, lead: string, text: string, ok = true): ActivityItem => ({
  id: String(id),
  href: `/queries/${id}`,
  time: "2026-12-18T11:58:00Z",
  timeLabel: ago,
  timeTitle: "18 Dec 2026, 11:58 UTC",
  lead,
  text,
  status: ok ? { tone: "success", label: "ok" } : { tone: "danger", label: "error" },
});

export const Queries: Story = {
  args: {
    title: "Recent queries",
    href: "/queries",
    caption: "The newest questions from AI tools",
    items: [
      query(5, "2m ago", "alice", "What is the fee schedule for premium accounts?"),
      query(4, "14m ago", "bob", "Summarise the onboarding checklist for new corporate clients and list every document they must sign"),
      query(3, "1h ago", "alice", "Who owns the payments service?", false),
    ],
    empty: { message: "No questions yet", href: "/help#connect", linkLabel: "Connect an AI tool" },
    viewAll: { href: "/queries", label: "View all" },
  },
};

const run = (id: string, ago: string, text: string, status: ActivityItem["status"]): ActivityItem => ({
  id,
  time: "2026-12-18T10:58:00Z",
  timeLabel: ago,
  timeTitle: "18 Dec 2026, 10:58 UTC",
  text,
  status,
});

export const Runs: Story = {
  args: {
    title: "Recent ingestion runs",
    href: "/ingestion",
    caption: "Since ingestion last started",
    items: [
      run("a", "1h ago", "https://github.com/Intelliware/juniper-bay-corpus", { tone: "success", label: "succeeded" }),
      run("b", "3h ago", "https://github.com/anthropics/anthropic-cookbook", { tone: "danger", label: "failed" }),
      run("c", "just now", "https://github.com/Intelliware/opencg", { tone: "pending", label: "running" }),
    ],
    empty: { message: "No runs since ingestion started", href: "/ingestion#run-now", linkLabel: "Run an ingestion" },
    viewAll: { href: "/ingestion", label: "Ingestion" },
  },
};

export const Empty: Story = { args: { ...Queries.args, items: [] } };

export const Loading: Story = { args: { ...Queries.args, items: [], loading: true } };

export const ErrorState: Story = {
  args: { ...Runs.args, items: [], error: "Ingestion didn't answer." },
};
