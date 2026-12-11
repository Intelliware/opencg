import { PageHeader } from "@/components/PageHeader";
import { PageSkeleton } from "@/components/PageSkeleton";
import { PAGES } from "@/lib/pages";

export default function Loading() {
  return (
    <>
      <PageHeader {...PAGES.queries} />
      <PageSkeleton variant="table" rows={10} filters={false} />
    </>
  );
}
