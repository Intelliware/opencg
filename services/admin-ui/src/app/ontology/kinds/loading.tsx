import { PageHeader } from "@/components/PageHeader";
import { PageSkeleton } from "@/components/PageSkeleton";
import { PAGES } from "@/lib/pages";

export default function Loading() {
  return (
    <>
      <PageHeader {...PAGES.kinds} breadcrumbs={[{ label: "Ontology", href: "/ontology" }, { label: PAGES.kinds.title }]} />
      <PageSkeleton variant="detail" />
    </>
  );
}
