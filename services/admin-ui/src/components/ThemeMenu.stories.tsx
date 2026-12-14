import type { Meta, StoryObj } from "@storybook/react";
import { ThemeProvider } from "next-themes";

import { ThemeMenu } from "./ThemeMenu";
import { DropdownMenu, DropdownMenuContent } from "@/components/ui/dropdown-menu";

/** ThemeMenu is a section of the user menu, so it is shown in an open menu. */
function OpenMenu({ forcedTheme }: { forcedTheme: string }) {
  return (
    <ThemeProvider attribute="class" defaultTheme={forcedTheme} enableSystem storageKey={`sb-theme-${forcedTheme}`}>
      <DropdownMenu open modal={false}>
        <DropdownMenuContent align="start" className="w-56">
          <ThemeMenu />
        </DropdownMenuContent>
      </DropdownMenu>
    </ThemeProvider>
  );
}

const meta: Meta<typeof OpenMenu> = {
  title: "Admin/ThemeMenu",
  component: OpenMenu,
  // The menu is portalled and absolutely positioned, so the story needs room.
  decorators: [
    (Story) => (
      <div className="h-56">
        <Story />
      </div>
    ),
  ],
};
export default meta;

type Story = StoryObj<typeof OpenMenu>;

export const Light: Story = { args: { forcedTheme: "light" } };
export const Dark: Story = { args: { forcedTheme: "dark" } };
export const System: Story = { args: { forcedTheme: "system" } };
