import { ChevronRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface Crumb {
  label: string;
  /** Omitted for the current page, which is the last crumb. */
  href?: string;
}

export interface PageHeaderProps {
  title: ReactNode;
  /** One line about the page; a skeleton while its numbers load. */
  description?: ReactNode;
  /** Detail pages only: the parent page, then the current one. */
  breadcrumbs?: Crumb[];
  /** Controls and badges about the whole page, at the right. */
  actions?: ReactNode;
  /**
   * For titles of unknown length, such as an entity's: wrap, clamp to two
   * lines, and always reserve two, so a one-line title and a long one leave
   * the content below in the same place. The full text stays in the `h1`.
   */
  clampTitle?: boolean;
  /** The full title as plain text, for the hover tooltip of a clamped title. */
  titleText?: string;
  className?: string;
}

/** Shared by the header and its loading placeholder, so the two are the same height. */
export const TITLE_CLASS = "text-2xl font-semibold leading-8 tracking-tight";
export const TWO_LINE_TITLE = "min-h-16";

/** Every route's header: one `h1`, the same size everywhere (design D7). */
export function PageHeader({
  title,
  description,
  breadcrumbs,
  actions,
  clampTitle = false,
  titleText,
  className,
}: PageHeaderProps) {
  return (
    <header className={cn("mb-6", className)}>
      {breadcrumbs?.length ? <Breadcrumbs crumbs={breadcrumbs} /> : null}
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1">
          <h1
            className={cn(TITLE_CLASS, clampTitle && cn(TWO_LINE_TITLE, "line-clamp-2 break-words"))}
            title={clampTitle ? titleText : undefined}
          >
            {title}
          </h1>
          {description ? <div className="mt-1 text-sm text-fg-muted">{description}</div> : null}
        </div>
        {actions ? <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
    </header>
  );
}

export function Breadcrumbs({ crumbs }: { crumbs: Crumb[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-1">
      <ol className="flex min-w-0 items-center gap-1 text-sm text-fg-muted">
        {crumbs.map((crumb, index) => (
          <li key={`${crumb.label}-${index}`} className={cn("flex min-w-0 items-center gap-1", !crumb.href && "flex-1")}>
            {index > 0 ? <ChevronRight className="h-3.5 w-3.5 shrink-0" aria-hidden /> : null}
            {crumb.href ? (
              <Link
                href={crumb.href}
                title={crumb.label}
                className="min-w-0 truncate rounded hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                {crumb.label}
              </Link>
            ) : (
              <span aria-current="page" className="truncate">
                {crumb.label}
              </span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}
