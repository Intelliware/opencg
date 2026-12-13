import { EntityFilters } from "./EntityFilters";
import { PageHeader } from "@/components/PageHeader";
import { PageSkeleton } from "@/components/PageSkeleton";
import { Skeleton } from "@/components/ui/skeleton";
import { PAGES } from "@/lib/pages";

export default function Loading() {
  return (
    <>
      {/* The description counts the results, so it waits for them. */}
      <PageHeader title={PAGES.entities.title} description={<Skeleton className="h-5 w-56" />} />
      {/* The real form, disabled: it wraps exactly as the loaded one does at every width. */}
      <EntityFilters disabled />
      <PageSkeleton variant="table" rows={10} filters={false} />
    </>
  );
}
