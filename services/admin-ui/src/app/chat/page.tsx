import type { Metadata } from "next";

import { PageHeader } from "@/components/PageHeader";
import { SandboxChat } from "@/components/SandboxChat";
import { PAGES } from "@/lib/pages";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.chat.title };

/**
 * Ask a question and see what the model was given. The conversation lives in
 * the browser tab only; the pipeline keeps the audit rows and nothing else.
 */
export default function ChatPage() {
  return (
    <>
      <PageHeader {...PAGES.chat} />
      <SandboxChat />
    </>
  );
}
