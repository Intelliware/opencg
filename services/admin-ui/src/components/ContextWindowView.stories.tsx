import type { Meta, StoryObj } from "@storybook/react";

import { ContextWindowView } from "./ContextWindowView";
import { EVENTS } from "./fixtures-sandbox";

const context = EVENTS.find((e) => e.event === "context");
if (context?.event !== "context") throw new Error("fixture");

const meta: Meta<typeof ContextWindowView> = { title: "Admin/ContextWindowView", component: ContextWindowView, args: { context: context.data } };
export default meta;
type Story = StoryObj<typeof ContextWindowView>;

export const Default: Story = {};
export const WithContextSize: Story = { args: { contextSize: 131072 } };
