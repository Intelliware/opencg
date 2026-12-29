import { GraphTabs } from "@/components/GraphTabs";
import { PageHeader } from "@/components/PageHeader";
import { PAGES } from "@/lib/pages";

export default function Loading() {
  return (
    <>
      <PageHeader {...PAGES.graph} />
      <GraphTabs pending />
    </>
  );
}
