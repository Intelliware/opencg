import { notFound } from "next/navigation";
import { Suspense } from "react";

import { testRoutesEnabled } from "@/lib/test-routes";

export const dynamic = "force-dynamic";

/**
 * Throws during render, so the e2e suite can check the error state with axe.
 * It exists only with OPENCG__ADMIN_UI__TEST_ROUTES=1 in dev or test; anywhere
 * else it is an ordinary 404 (design D10).
 */
export default function E2EFault() {
  if (!testRoutesEnabled()) notFound();
  // Inside a Suspense boundary, as every real route's body is (its loading.tsx,
  // or the overview's own boundary): the server hands just that subtree to the
  // browser to render, which is where the error boundary catches it.
  return (
    <Suspense>
      <Fault />
    </Suspense>
  );
}

function Fault(): never {
  throw new Error("Deliberate render error from the e2e fault route");
}
