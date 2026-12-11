"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import type { Entity, UnderstandingRatingResponse } from "@opencg/shared";
import { EntityDetail } from "@/components/EntityDetail";
import { PermissionDenied } from "@/components/PermissionDenied";
import { checkProxyAuth } from "@/lib/proxy-client";

export function EntityDetailView({
  entity,
  canEditDescription = false,
}: {
  entity: Entity;
  canEditDescription?: boolean;
}) {
  const router = useRouter();
  const [showFullBody, setShowFullBody] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [denied, setDenied] = useState<string | null>(null);

  const handleTombstone = async () => {
    if (!confirm("Soft-delete this entity? It will be excluded from future retrievals.")) {
      return;
    }
    setBusy(true);
    setError(null);
    setDenied(null);
    const res = await fetch(`/api/proxy/entities/${entity.entity_id}`, {
      method: "DELETE",
    });
    setBusy(false);
    const auth = await checkProxyAuth(res, "tombstone this entity");
    if (auth.kind === "signin") return;
    if (auth.kind === "denied") {
      setDenied(auth.action);
      return;
    }
    if (!res.ok) {
      setError(`Tombstone failed (${res.status})`);
      return;
    }
    router.refresh();
  };

  // Resolves to an error message for the editor to show, or nothing on success.
  const handleSaveDescription = async (text: string | null): Promise<string | null> => {
    setDenied(null);
    const res = await fetch(`/api/proxy/entities/${entity.entity_id}`, {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ description: text }),
    });
    const auth = await checkProxyAuth(res, "edit this entity's description");
    if (auth.kind === "signin") return null;
    if (auth.kind === "denied") return auth.message;
    if (!res.ok) {
      const body = (await res.json().catch(() => ({}))) as {
        detail?: { message?: string } | string;
      };
      const message = typeof body.detail === "string" ? body.detail : body.detail?.message;
      return `Save failed (${res.status})${message ? `: ${message}` : ""}`;
    }
    router.refresh();
    return null;
  };

  // Rating writes the same way as the description editor: the proxy passes the
  // pipeline's status through; resolve to the response, or an error message.
  const handleRateUnderstanding = async (
    score: number,
    comment: string | null,
  ): Promise<UnderstandingRatingResponse | string> => {
    const res = await fetch(`/api/proxy/entities/${entity.entity_id}/understanding/rating`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(comment ? { score, comment } : { score }),
    });
    const auth = await checkProxyAuth(res, "rate this document's understanding");
    if (auth.kind === "signin") return "Signing in…";
    if (auth.kind === "denied") return auth.message;
    if (!res.ok) {
      const body = (await res.json().catch(() => ({}))) as {
        detail?: { message?: string } | string;
      };
      const message = typeof body.detail === "string" ? body.detail : body.detail?.message;
      return `Save failed (${res.status})${message ? `: ${message}` : ""}`;
    }
    return (await res.json()) as UnderstandingRatingResponse;
  };

  return (
    <>
      {denied ? <PermissionDenied action={denied} className="mb-3" /> : null}
      {error ? (
        <div className="mb-3 rounded-md border border-destructive/50 p-3 text-sm text-red-600 dark:text-red-400">
          {error}
        </div>
      ) : null}
      <EntityDetail
        entity={entity}
        showFullBody={showFullBody}
        onToggleFullBody={() => setShowFullBody((v) => !v)}
        onTombstone={busy ? undefined : handleTombstone}
        canEditDescription={canEditDescription}
        onSaveDescription={handleSaveDescription}
        onRateUnderstanding={handleRateUnderstanding}
      />
    </>
  );
}
