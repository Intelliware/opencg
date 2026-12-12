"use client";

import type { RelationshipType } from "@opencg/shared";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { adminWrite } from "@/lib/admin-write";
import { ConfirmDialog } from "./ConfirmDialog";
import { RelationshipTypeBadge } from "./RelationshipTypeBadge";

const JSON_HEADERS = { "content-type": "application/json" };

export function VocabRow({ item }: { item: RelationshipType }) {
  const router = useRouter();
  const [description, setDescription] = useState(item.description);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  async function write(url: string, body: object, action: string, success: string, method = "POST") {
    setBusy(true);
    try {
      const result = await adminWrite(url, { method, headers: JSON_HEADERS, body: JSON.stringify(body) }, { action, success });
      if (result.ok) router.refresh();
    } finally {
      setBusy(false);
    }
  }
  function save() {
    return write(`/api/proxy/graph/vocab/${item.name}`, { description }, "edit this relationship type", "Description saved", "PATCH");
  }
  async function deprecate(reason = "admin deprecation") {
    await write(
      `/api/proxy/graph/vocab/${item.name}/deprecate`,
      { reason },
      "deprecate this relationship type",
      "Relationship type deprecated",
    );
    setConfirming(false);
  }
  return (
    <div className="grid grid-cols-[160px_1fr_auto] items-center gap-3 border-b px-2 py-2.5 text-sm">
      <RelationshipTypeBadge type={item.name} />
      <Input aria-label={`${item.name} description`} value={description} onChange={(event) => setDescription(event.target.value)} className="h-8" />
      <span className="flex gap-1.5">
        <Button size="sm" variant="secondary" disabled={busy} onClick={save}>Save</Button>
        <Button size="sm" variant="destructive" disabled={busy} onClick={() => setConfirming(true)}>Deprecate</Button>
      </span>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Deprecate ${item.name}?`}
        description="New relationships of this type are rejected. Existing ones are kept, and the type stays listed as deprecated."
        confirmLabel="Deprecate"
        reason={{ defaultValue: "admin deprecation" }}
        busy={busy}
        onConfirm={(reason) => void deprecate(reason)}
      />
    </div>
  );
}
