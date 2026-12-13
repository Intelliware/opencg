import type { Meta, StoryObj } from "@storybook/react";
import { useState } from "react";
import { ClientIdFields } from "./ClientIdFields";

function Fields({ open: initialOpen, clientId = "", port = "" }: { open: boolean; clientId?: string; port?: string }) {
  const [value, setValue] = useState({ clientId, port });
  const [open, setOpen] = useState(initialOpen);
  return <ClientIdFields value={value} onChange={setValue} open={open} onOpenChange={setOpen} />;
}

export default {
  title: "Connect/ClientIdFields",
  component: Fields,
  decorators: [(Story) => <div className="max-w-xl"><Story /></div>],
} satisfies Meta<typeof Fields>;

type Story = StoryObj<typeof Fields>;

export const Closed: Story = { args: { open: false } };
export const Open: Story = { args: { open: true } };
export const Filled: Story = { args: { open: true, clientId: "opencg-claude-code", port: "33418" } };
