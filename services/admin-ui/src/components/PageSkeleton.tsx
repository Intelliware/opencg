import { Breadcrumbs, type Crumb, TWO_LINE_TITLE } from "@/components/PageHeader";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export type PageSkeletonProps =
  /** A list page's body: a filter bar and rows. */
  | { variant: "table"; rows?: number; filters?: boolean }
  /** The graph map: its tab bar, toolbar and the canvas at its final height. */
  | { variant: "canvas" }
  /** A detail page's body: the field card and its sections. */
  | { variant: "detail" }
  /**
   * A detail page's header, whose title comes from the read: the static
   * parent crumb, the title slot and a description line, at the final
   * header's height (design D7). Two title lines where the title's length is
   * unknown (an entity's, which the header clamps to two); one where it never
   * wraps ("Audit #42"), so the body does not jump up when the data arrives.
   */
  | { variant: "header"; parent: Crumb; titleLines?: 1 | 2 };

type Props = PageSkeletonProps & {
  /**
   * Announce "Loading…" to screen readers. A detail page shows two skeletons,
   * header and body, and turns this off on the second so it is said once.
   */
  announce?: boolean;
};

/**
 * What a route shows while its server data loads. Each block has the height of
 * what replaces it, so the swap moves nothing; the shimmer stops under reduced
 * motion with the rest of the app's animation.
 */
export function PageSkeleton({ announce = true, ...props }: Props) {
  return (
    <div aria-busy="true" aria-live={announce ? "polite" : undefined}>
      {announce ? <span className="sr-only">Loading…</span> : null}
      <Variant {...props} />
    </div>
  );
}

function Variant(props: PageSkeletonProps) {
  switch (props.variant) {
    case "header":
      return (
        <div className="mb-6">
          <Breadcrumbs crumbs={[props.parent, { label: "Loading…" }]} />
          {props.titleLines === 1 ? (
            <div className="flex h-8 items-center">
              <Skeleton className="h-7 w-48" />
            </div>
          ) : (
            <div className={cn(TWO_LINE_TITLE, "flex flex-col justify-center gap-2")}>
              <Skeleton className="h-7 w-3/4 max-w-xl" />
              <Skeleton className="h-7 w-1/2 max-w-md" />
            </div>
          )}
          <Skeleton className="mt-1 h-5 w-48" />
        </div>
      );
    case "table":
      return (
        <div className="space-y-3">
          {props.filters === false ? null : <Skeleton className="h-[3.75rem] w-full rounded-md" />}
          <div className="overflow-hidden rounded-md border">
            <Skeleton className="h-9 w-full rounded-none" />
            {Array.from({ length: props.rows ?? 8 }, (_, index) => (
              <div key={index} className="flex h-10 items-center gap-3 border-t px-3">
                <Skeleton className="h-4 flex-1" />
                <Skeleton className="h-4 w-16" />
                <Skeleton className="hidden h-4 w-24 sm:block" />
              </div>
            ))}
          </div>
        </div>
      );
    case "canvas":
      return (
        <div className="space-y-4">
          <Skeleton className="h-9 w-80 max-w-full rounded-lg" />
          <Skeleton className="h-7 w-24" />
          <Skeleton className="h-9 w-full max-w-md" />
          <Skeleton className="h-[560px] w-full rounded-lg" />
        </div>
      );
    case "detail":
      return (
        <div className="space-y-4">
          <Skeleton className="h-40 w-full rounded-lg" />
          <Skeleton className="h-6 w-24" />
          <Skeleton className="h-28 w-full rounded-lg" />
          <Skeleton className="h-6 w-24" />
          <Skeleton className="h-48 w-full rounded-md" />
        </div>
      );
  }
}
