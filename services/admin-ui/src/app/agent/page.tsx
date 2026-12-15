import type { Metadata } from "next";

import { AgentRunner } from "@/components/AgentRunner";
import { PageHeader } from "@/components/PageHeader";
import { PAGES } from "@/lib/pages";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.agent.title };

/**
 * Give an agent a goal and watch how it navigates openCG. The run lives in the
 * browser tab only; the pipeline keeps the audit rows and nothing else.
 */
export default function AgentPage() {
  return (
    <>
      <PageHeader {...PAGES.agent} />
      <AgentRunner />
    </>
  );
}
