import { PageHeader } from "@/components/PageHeader";
import { PageSkeleton } from "@/components/PageSkeleton";
import { Skeleton } from "@/components/ui/skeleton";
import { PAGES } from "@/lib/pages";

export default function Loading() {
  return (
    <>
      <PageHeader {...PAGES.vectors} />
      <Skeleton className="mb-3 h-4 w-72 max-w-full" />
      <PageSkeleton variant="table" rows={6} filters={false} />
    </>
  );
}
