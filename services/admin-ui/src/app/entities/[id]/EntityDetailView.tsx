"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import type { Entity, UnderstandingRatingResponse } from "@opencg/shared";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { EntityDetail } from "@/components/EntityDetail";
import { PermissionDenied } from "@/components/PermissionDenied";
import { adminWrite } from "@/lib/admin-write";
import { checkProxyAuth } from "@/lib/proxy-client";

export function EntityDetailView({ entity, canEditDescription = false, showTitle = true }: { entity: Entity; canEditDescription?: boolean; showTitle?: boolean }) {
  const router = useRouter();
  const [showFullBody, setShowFullBody] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [denied, setDenied] = useState<string | null>(null);

  const handleTombstone = async () => {
    setBusy(true);
    setError(null);
    setDenied(null);
    try {
      const result = await adminWrite(
        `/api/proxy/entities/${entity.entity_id}`,
        { method: "DELETE" },
        { action: "tombstone this entity", success: "Entity tombstoned" },
      );
      if (result.ok) {
        router.refresh();
      } else if (result.kind === "denied") {
        setDenied(result.action ?? "tombstone this entity");
      } else if (result.kind === "error") {
        setError(result.message);
      }
    } finally {
      setBusy(false);
      setConfirming(false);
    }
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
        <div className="mb-3 rounded-md border border-danger/50 p-3 text-sm text-danger-fg">
          {error}
        </div>
      ) : null}
      <EntityDetail
        entity={entity}
        showTitle={showTitle}
        showFullBody={showFullBody}
        onToggleFullBody={() => setShowFullBody((v) => !v)}
        onTombstone={busy ? undefined : () => setConfirming(true)}
        canEditDescription={canEditDescription}
        onSaveDescription={handleSaveDescription}
        onRateUnderstanding={handleRateUnderstanding}
      />
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Tombstone this entity?"
        description="It is soft-deleted and excluded from future retrievals. You can't undo this from the admin UI."
        confirmLabel="Tombstone"
        busy={busy}
        onConfirm={() => void handleTombstone()}
      />
    </>
  );
}
