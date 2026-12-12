"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import type { Entity } from "@opencg/shared";
import { EntityDetail } from "@/components/EntityDetail";
import { PermissionDenied } from "@/components/PermissionDenied";
import { checkProxyAuth } from "@/lib/proxy-client";

export function EntityDetailView({ entity, canEditDescription = false, showTitle = true }: { entity: Entity; canEditDescription?: boolean; showTitle?: boolean }) {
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
        onTombstone={busy ? undefined : handleTombstone}
        canEditDescription={canEditDescription}
        onSaveDescription={handleSaveDescription}
      />
    </>
  );
}
