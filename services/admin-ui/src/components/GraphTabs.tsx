"use client";

import { useEffect, useState, useTransition, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import { PageSkeleton } from "@/components/PageSkeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export const GRAPH_TABS = [
  { value: "map", label: "Map" },
  { value: "concepts", label: "Concepts" },
  { value: "candidates", label: "Candidates" },
  { value: "vocabulary", label: "Vocabulary" },
] as const;

export type GraphTab = (typeof GRAPH_TABS)[number]["value"];

/** The view a `/graph` URL shows; an old `concept_id` link opens the Concepts list. */
export function graphTabOf(params: { tab?: string | null; concept_id?: string | null }): GraphTab {
  if (params.concept_id) return "concepts";
  return GRAPH_TABS.find((t) => t.value === params.tab)?.value ?? "map";
}

/**
 * The graph page's views as a tab list. Arrow keys, Home and End move focus;
 * Enter or Space opens the view at `/graph?tab=<view>`, and the server renders
 * only that view's content, so each view stays a deep link.
 */
export function GraphTabs({
  tab,
  pending: forcePending = false,
  children,
}: {
  /** The view the server rendered; read from the URL when absent (the route's loading state). */
  tab?: GraphTab;
  /** Show the skeleton in place of the content (the route's loading state, stories). */
  pending?: boolean;
  children?: ReactNode;
}) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const current = tab ?? graphTabOf({ tab: searchParams.get("tab"), concept_id: searchParams.get("concept_id") });
  const [isPending, startTransition] = useTransition();
  const [requested, setRequested] = useState<GraphTab | null>(null);

  // The server answered with the requested view (or the user went Back).
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the rendered view comes from the server; this forgets the request it answered
    setRequested(null);
  }, [current]);

  const selected = requested ?? current;
  const showSkeleton = forcePending || (selected !== current && (isPending || requested !== null));

  return (
    <Tabs
      value={selected}
      activationMode="manual"
      onValueChange={(value) => {
        if (value === current) return;
        setRequested(value as GraphTab);
        startTransition(() => router.push(`/graph?tab=${value}`));
      }}
      className="space-y-4"
    >
      {/* Below 640 px a four-column grid at full width, so all four fit at 360 px. */}
      <TabsList aria-label="Graph views" className="grid h-auto w-full grid-cols-4 sm:inline-flex sm:h-9 sm:w-auto">
        {GRAPH_TABS.map((item) => (
          <TabsTrigger key={item.value} value={item.value} className="min-w-0 px-1 text-[13px] sm:px-3 sm:text-sm">
            {item.label}
          </TabsTrigger>
        ))}
      </TabsList>
      <TabsContent value={selected} className="mt-0 focus-visible:ring-offset-0" aria-busy={showSkeleton || undefined}>
        {showSkeleton ? (
          selected === "map" ? (
            <PageSkeleton variant="canvas" />
          ) : (
            <PageSkeleton variant="table" filters={selected !== "vocabulary"} />
          )
        ) : (
          children
        )}
      </TabsContent>
    </Tabs>
  );
}
