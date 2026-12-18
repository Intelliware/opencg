import Link from "next/link";
import type { ReactNode } from "react";

import { ErrorState } from "@/components/ErrorState";
import { OverviewCard } from "@/components/OverviewCard";

export interface RankedListItem {
  label: string;
  value: number;
  href?: string;
}

export interface RankedListProps {
  title: string;
  /** Where the card's title links to. */
  href?: string;
  /** What the rows count. */
  caption?: string;
  items: RankedListItem[];
  /** "and 3 more sources": what the list left out. */
  more?: string;
  formatValue?: (value: number) => string;
  emptyMessage?: ReactNode;
  loading?: boolean;
  /** The failed read, named. Shown instead of the rows. */
  error?: string;
}

export function RankedList({
  title,
  href,
  caption,
  items,
  more,
  formatValue = (v) => v.toLocaleString("en-CA"),
  emptyMessage = "No data",
  loading,
  error,
}: RankedListProps) {
  const max = Math.max(...items.map((i) => i.value), 1);
  return (
    <OverviewCard
      title={title}
      href={href}
      caption={caption}
      size="panel"
      state={loading ? "loading" : error ? "error" : items.length === 0 ? "empty" : "loaded"}
      empty={emptyMessage}
      error={<ErrorState variant="card" title="Couldn't load" description={error} />}
    >
      <ul className="space-y-1">
        {items.map((item) => (
          <li key={item.label} className="relative h-8">
            <div
              className="absolute inset-y-0 left-0 rounded bg-primary/10"
              style={{ width: `${Math.max((item.value / max) * 100, 2)}%` }}
            />
            <div className="relative flex h-full items-center justify-between px-2 text-sm">
              {item.href ? (
                <Link href={item.href} className="relative z-10 truncate font-medium text-foreground hover:underline">
                  {item.label}
                </Link>
              ) : (
                <span className="truncate font-medium">{item.label}</span>
              )}
              <span className="ml-2 tabular-nums text-fg-muted">{formatValue(item.value)}</span>
            </div>
          </li>
        ))}
      </ul>
      {more ? <p className="mt-1 px-2 text-xs text-fg-muted">{more}</p> : null}
    </OverviewCard>
  );
}
