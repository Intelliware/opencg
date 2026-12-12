"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import type { Entity } from "@opencg/shared";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { EntityDetail } from "@/components/EntityDetail";
import { PermissionDenied } from "@/components/PermissionDenied";
import { adminWrite } from "@/lib/admin-write";

/** The page header shows the title and the tombstone badge, so the body is told to leave them out. */
export function EntityDetailView({ entity, showTitle = true }: { entity: Entity; showTitle?: boolean }) {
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
