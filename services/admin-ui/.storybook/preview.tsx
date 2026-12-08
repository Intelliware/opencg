import type { Preview } from "@storybook/react";
import React, { useEffect } from "react";
import "../src/app/globals.css";
import "@fontsource-variable/inter/wght.css";
import "./preview.css";

import { WCAG_TAGS } from "../e2e/a11y-exceptions";
import { TooltipProvider } from "../src/components/ui/tooltip";
import { markPlatform } from "../src/lib/platform";

// layout.tsx inlines this in the document head; Storybook has no layout, so
// run it once here and shortcut hints match the machine viewing them.
markPlatform();

// Capitalised: Storybook renders decorators inside a React render, so hooks
// are valid here; the name tells eslint-plugin-react-hooks the same.
const WithTheme = (Story: React.ComponentType, context: { globals: { theme?: string } }) => {
  const theme = context.globals.theme ?? "light";
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);
  return (
    <TooltipProvider>
      <div className="bg-background font-sans p-4 text-foreground">
        <Story />
      </div>
    </TooltipProvider>
  );
};

const preview: Preview = {
  parameters: {
    controls: { expanded: true },
    // The a11y panel checks the same WCAG 2.2 A and AA rules as the gates.
    a11y: { options: { runOnly: { type: "tag", values: [...WCAG_TAGS] } } },
  },
  globalTypes: {
    theme: {
      description: "Color theme",
      toolbar: {
        title: "Theme",
        icon: "mirror",
        items: ["light", "dark"],
        dynamicTitle: true,
      },
    },
  },
  initialGlobals: { theme: "light" },
  decorators: [WithTheme],
};

export default preview;
