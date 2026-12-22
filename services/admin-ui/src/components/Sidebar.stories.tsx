import type { Meta, StoryObj } from "@storybook/react";

import { Sidebar } from "./Sidebar";
import { ThemeProvider } from "@/components/ThemeProvider";

const meta: Meta<typeof Sidebar> = {
  title: "Admin/Sidebar",
  component: Sidebar,
  parameters: { layout: "fullscreen" },
  decorators: [
    (Story) => (
      <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
        {/* The desktop sidebar is fixed, so give it a viewport to pin to. */}
        <div className="relative h-[560px]">
          <Story />
        </div>
      </ThemeProvider>
    ),
  ],
};
export default meta;

type Story = StoryObj<typeof Sidebar>;

/** `none` mode at full width: no principal, and the user menu offers no sign-out. */
export const Default: Story = {
  args: { onToggleCollapse: () => {} },
};

/** `oidc` mode: the signed-in principal names the user menu. */
export const SignedIn: Story = {
  args: { user: { principal: "alice", roles: ["admin", "reader"] }, onToggleCollapse: () => {} },
};

/** A caller whose token names a tenant: shown after the roles. */
export const SignedInWithTenant: Story = {
  args: { user: { principal: "dave", roles: ["admin", "reader"], tenant: "acme" }, onToggleCollapse: () => {} },
};

/** The 52 px rail. Every name survives, in the tooltips. */
export const Collapsed: Story = {
  args: { collapsed: true, user: { principal: "alice", roles: ["admin"] }, onToggleCollapse: () => {} },
};

/** Inside the phone drawer: in the flow, always labelled, no collapse control. */
export const Drawer: Story = {
  args: { variant: "drawer", user: { principal: "alice", roles: ["admin"] } },
  decorators: [
    (Story) => (
      <div className="h-[560px] w-64 border-r">
        <Story />
      </div>
    ),
  ],
};
