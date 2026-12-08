import { PageHeader } from "@/components/PageHeader";
import { PageSkeleton } from "@/components/PageSkeleton";
import { Skeleton } from "@/components/ui/skeleton";
import { PAGES } from "@/lib/pages";

export default function Loading() {
  return (
    <>
      {/* The description counts the queries, so it waits for them. */}
      <PageHeader title={PAGES.queries.title} description={<Skeleton className="h-5 w-96 max-w-full" />} />
      <PageSkeleton variant="table" rows={10} filters={false} />
    </>
  );
}
