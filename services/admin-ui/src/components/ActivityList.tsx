import { AlertCircle, CheckCircle2, CircleDashed, Loader2, type LucideIcon } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { ErrorState } from "@/components/ErrorState";
import { OverviewCard } from "@/components/OverviewCard";
import { cn } from "@/lib/utils";

export type ActivityTone = "success" | "danger" | "neutral" | "pending";

const TONES: Record<ActivityTone, { icon: LucideIcon; className: string }> = {
  success: { icon: CheckCircle2, className: "text-success-fg" },
  danger: { icon: AlertCircle, className: "text-danger-fg" },
  neutral: { icon: CircleDashed, className: "text-fg-muted" },
  pending: { icon: Loader2, className: "text-fg-muted" },
};

export interface ActivityItem {
  id: string;
  /** Where the row opens. Runs have no detail page, so theirs have none. */
  href?: string;
  /** ISO time, for `<time dateTime>`. */
  time: string;
  /** Relative time, formatted on the server: "2m ago". */
  timeLabel: string;
  /** Absolute time for the element's `title`. */
  timeTitle: string;
  /** Who or what, before the text: the principal, or nothing. */
  lead?: string;
  /** The query or repository, on one line; the full text is in `title`. */
  text: string;
  status: { tone: ActivityTone; label: string };
}

export interface ActivityListProps {
  title: string;
  /** Where the card's title links to. */
  href?: string;
  caption?: string;
  items: ActivityItem[];
  /** The empty state: what's missing and where to start. */
  empty: { message: string; href: string; linkLabel: string };
  /** The link under the rows: "View all". */
  viewAll?: { href: string; label: string };
  loading?: boolean;
  /** The failed read, named. Shown instead of the rows. */
  error?: string;
}

/** At most five rows are shown, so content never pushes the card past its height. */
const MAX_ROWS = 5;

export function ActivityList({ title, href, caption, items, empty, viewAll, loading, error }: ActivityListProps) {
  const emptyNode: ReactNode = (
    <p>
      {empty.message}.{" "}
      <Link href={empty.href} className="relative z-10 font-medium text-foreground underline underline-offset-2">
        {empty.linkLabel}
      </Link>
    </p>
  );
  return (
    <OverviewCard
      title={title}
      href={href}
      caption={caption}
      size="panel"
      state={loading ? "loading" : error ? "error" : items.length === 0 ? "empty" : "loaded"}
      empty={emptyNode}
      error={<ErrorState variant="card" title="Couldn't load" description={error} />}
    >
      <ul className="divide-y">
        {items.slice(0, MAX_ROWS).map((item) => {
          const { icon: Icon, className } = TONES[item.status.tone];
          const label = [item.lead, item.text].filter(Boolean).join(" · ");
          return (
            <li key={item.id} className="flex h-9 items-center gap-2 text-sm">
              <time dateTime={item.time} title={item.timeTitle} className="w-16 shrink-0 text-xs text-fg-muted">
                {item.timeLabel}
              </time>
              {item.lead ? <span className="max-w-[6rem] shrink-0 truncate text-fg-muted">{item.lead}</span> : null}
              {item.href ? (
                <Link href={item.href} title={item.text} className="relative z-10 min-w-0 flex-1 truncate hover:underline">
                  <span className="sr-only">{label}</span>
                  <span aria-hidden>{item.text}</span>
                </Link>
              ) : (
                <span title={item.text} className="min-w-0 flex-1 truncate">
                  {item.text}
                </span>
              )}
              <span className={cn("flex shrink-0 items-center gap-1 text-xs", className)}>
                <Icon className={cn("h-3.5 w-3.5", item.status.tone === "pending" && "animate-spin")} aria-hidden />
                {item.status.label}
              </span>
            </li>
          );
        })}
      </ul>
      {viewAll ? (
        <Link
          href={viewAll.href}
          className="relative z-10 mt-auto self-end pt-1 text-xs font-medium text-foreground hover:underline"
        >
          {viewAll.label}
        </Link>
      ) : null}
    </OverviewCard>
  );
}
