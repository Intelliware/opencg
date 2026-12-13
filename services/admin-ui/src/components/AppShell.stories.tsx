import type { Meta, StoryObj } from "@storybook/react";

import { AppShell } from "./AppShell";
import { ThemeProvider } from "@/components/ThemeProvider";

const alice = { principal: "alice", roles: ["admin", "reader"] };

function Page() {
  return (
    <>
      <h1 className="text-xl font-semibold tracking-tight">Overview</h1>
      <p className="pt-1 text-sm text-fg-muted">What&rsquo;s in your catalogue and how it&rsquo;s used.</p>
      <div className="grid gap-4 pt-6 sm:grid-cols-2 lg:grid-cols-4">
        {["Entities", "Queries", "Candidates", "Connectors"].map((label) => (
          <div key={label} className="rounded-lg border bg-card p-4 shadow-1">
            <p className="text-xs text-fg-muted">{label}</p>
            <p className="pt-1 text-xl font-semibold tabular-nums">1,524</p>
          </div>
        ))}
      </div>
    </>
  );
}

const meta: Meta<typeof AppShell> = {
  title: "Admin/AppShell",
  component: AppShell,
  parameters: { layout: "fullscreen" },
  decorators: [
    (Story) => (
      <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
        <Story />
      </ThemeProvider>
    ),
  ],
  args: { children: <Page /> },
};
export default meta;

type Story = StoryObj<typeof AppShell>;

/** `oidc` mode at full width. */
export const SignedIn: Story = {
  args: { user: alice },
};

/** The sidebar as it comes back from a reload after `[`. */
export const Collapsed: Story = {
  args: { user: alice, initialCollapsed: true },
};

/** `none` mode: the banner above the page, and no sign-out anywhere. */
export const LocalMode: Story = {
  args: { open: true },
};

/** 360 px: the top bar and drawer replace the sidebar, and the content is full width. */
export const Phone: Story = {
  args: { user: alice },
  parameters: { viewport: { defaultViewport: "mobile1" } },
  globals: { viewport: { value: "mobile1" } },
};
