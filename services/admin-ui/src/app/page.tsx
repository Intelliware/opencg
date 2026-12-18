import type { Metadata } from "next";
import { Suspense } from "react";

import { PageHeader } from "@/components/PageHeader";
import { PAGES } from "@/lib/pages";

import { OverviewBody, OverviewSkeleton } from "./overview-sections";

export const dynamic = "force-dynamic";

// The root layout's title template applies to child segments, not to the page
// in its own segment, so the overview spells its title out.
export const metadata: Metadata = { title: { absolute: `${PAGES.overview.title} · openCG` } };

// The overview has no loading.tsx: a root one would wrap every route, and it
// made row clicks hang on Next 15.5 (design D7). Its body streams in instead,
// in two levels (design D1): see overview-sections.tsx.
export default function HomePage() {
  return (
    <>
      <PageHeader {...PAGES.overview} />
      <Suspense fallback={<OverviewSkeleton />}>
        <OverviewBody />
      </Suspense>
    </>
  );
}
