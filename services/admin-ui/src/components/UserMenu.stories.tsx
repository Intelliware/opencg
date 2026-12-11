import type { Meta, StoryObj } from "@storybook/react";

import { UserMenu } from "./UserMenu";
import { ThemeProvider } from "@/components/ThemeProvider";

const meta: Meta<typeof UserMenu> = {
  title: "Admin/UserMenu",
  component: UserMenu,
  decorators: [
    (Story) => (
      <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
        {/* The menu opens upwards, as it does from the sidebar footer. */}
        <div className="flex h-96 w-60 items-end border-r">
          <Story />
        </div>
      </ThemeProvider>
    ),
  ],
};
export default meta;

type Story = StoryObj<typeof UserMenu>;

/** `oidc` mode, closed: the trigger is named "Signed in as alice". */
export const SignedIn: Story = {
  args: { user: { principal: "alice", roles: ["admin", "reader"] } },
};

/** The same menu open: theme, shortcuts, help and sign-out. */
export const SignedInOpen: Story = {
  args: { user: { principal: "alice", roles: ["admin", "reader"] }, defaultOpen: true },
};

/** `none` mode: "Local mode, not signed in", and no sign-out. */
export const LocalMode: Story = {
  args: { defaultOpen: true },
};

/** In the 52 px rail: the avatar alone, named by the trigger's tooltip. */
export const Compact: Story = {
  args: { user: { principal: "alice", roles: ["admin"] }, compact: true },
  decorators: [
    (Story) => (
      <div className="flex h-96 w-[52px] items-end border-r">
        <Story />
      </div>
    ),
  ],
};
