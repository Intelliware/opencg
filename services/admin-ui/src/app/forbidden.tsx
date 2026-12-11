import type { Metadata } from "next";

import { PageHeader } from "@/components/PageHeader";
import { PermissionDenied } from "@/components/PermissionDenied";

export const metadata: Metadata = { title: "Access denied" };

// Rendered by forbidden() when the pipeline answers 403 to a page's read.
export default function Forbidden() {
  return (
    <>
      <PageHeader title="Access denied" description="Your roles do not include this page." />
      <PermissionDenied action="view this page" />
    </>
  );
}
