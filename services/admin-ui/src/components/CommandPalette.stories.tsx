import type { Meta, StoryObj } from "@storybook/react";

import { CommandPalette } from "./CommandPalette";
import { ThemeProvider } from "@/components/ThemeProvider";

const meta: Meta<typeof CommandPalette> = {
  title: "Admin/CommandPalette",
  component: CommandPalette,
  parameters: { layout: "fullscreen" },
  decorators: [
    (Story) => (
      <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
        <div className="min-h-[640px]">
          <Story />
        </div>
      </ThemeProvider>
    ),
  ],
  args: {
    open: true,
    onOpenChange: () => {},
    onToggleSidebar: () => {},
    onOpenShortcuts: () => {},
    signedIn: false,
  },
};
export default meta;

type Story = StoryObj<typeof CommandPalette>;

/** Just opened: every page, then every action, each with its shortcut. */
export const Empty: Story = {};

/** Text that matches no command: the hand-offs lead, and Enter searches vectors for it. */
export const TypedQuery: Story = {
  args: { defaultQuery: "fee schedule" },
};

/** Text that matches a page: it comes first, and the hand-offs follow. */
export const MatchingQuery: Story = {
  args: { defaultQuery: "ent" },
};

/** `none` mode: no one is signed in, so there is no Sign out. */
export const LocalMode: Story = {
  args: { defaultQuery: "sign" },
};

/** `oidc` mode: Sign out is offered, and submits the same form as the user menu. */
export const SignedIn: Story = {
  args: { signedIn: true, defaultQuery: "sign" },
};
