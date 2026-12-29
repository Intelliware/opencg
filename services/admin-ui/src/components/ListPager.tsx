import Link from "next/link";
import { ChevronLeft, ChevronRight } from "lucide-react";

import { Button } from "@/components/ui/button";
import { PAGE_SIZE, pageHref, pageOffset } from "@/lib/paging";
import { cn } from "@/lib/utils";

export interface ListPagerProps {
  /** The page's path, e.g. `/graph`. */
  path: string;
  /** The URL's other parameters, kept on every page link. */
  params: Record<string, string | undefined>;
  page: number;
  /** Rows on this page. */
  count: number;
  hasMore: boolean;
  /** What the list holds, for the navigation's name: "concepts". */
  noun: string;
  className?: string;
}

/** Previous and Next for a paged graph list, with the range shown. */
export function ListPager({ path, params, page, count, hasMore, noun, className }: ListPagerProps) {
  const first = pageOffset(page, PAGE_SIZE) + 1;
  if (count === 0 && page > 1) {
    return (
      <p className={cn("text-sm text-fg-muted", className)}>
        No more results.{" "}
        <Link href={pageHref(path, params, 1)} className="font-medium text-primary underline-offset-4 hover:underline">
          Back to the first page
        </Link>
      </p>
    );
  }
  if (count === 0 || (page === 1 && !hasMore)) return null;
  return (
    <nav aria-label={`Pages of ${noun}`} className={cn("flex flex-wrap items-center gap-2 text-sm", className)}>
      <span className="mr-auto tabular-nums text-fg-muted">
        Showing {first}–{first + count - 1}
      </span>
      {page > 1 ? (
        <Button asChild variant="outline" size="sm">
          <Link href={pageHref(path, params, page - 1)}>
            <ChevronLeft className="h-4 w-4" aria-hidden />
            Previous
          </Link>
        </Button>
      ) : (
        <Button variant="outline" size="sm" disabled>
          <ChevronLeft className="h-4 w-4" aria-hidden />
          Previous
        </Button>
      )}
      {hasMore ? (
        <Button asChild variant="outline" size="sm">
          <Link href={pageHref(path, params, page + 1)}>
            Next
            <ChevronRight className="h-4 w-4" aria-hidden />
          </Link>
        </Button>
      ) : (
        <Button variant="outline" size="sm" disabled>
          Next
          <ChevronRight className="h-4 w-4" aria-hidden />
        </Button>
      )}
    </nav>
  );
}
