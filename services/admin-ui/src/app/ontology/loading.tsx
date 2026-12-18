import { PageHeader } from "@/components/PageHeader";
import { PageSkeleton } from "@/components/PageSkeleton";
import { Skeleton } from "@/components/ui/skeleton";
import { PAGES } from "@/lib/pages";

/** The real header, then the tree column at its fixed width beside rows of final height. */
export default function Loading() {
  return (
    <>
      <PageHeader {...PAGES.ontology} />
      <div aria-busy="true" className="grid gap-6 md:grid-cols-[16rem_minmax(0,1fr)]">
        <span className="sr-only">Loading…</span>
        <div className="hidden space-y-2 md:block">
          <Skeleton className="h-9 w-full" />
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-7 w-full" />)}
        </div>
        <PageSkeleton variant="table" rows={10} filters={false} announce={false} />
      </div>
    </>
  );
}
