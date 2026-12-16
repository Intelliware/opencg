"use client";

import type { RelationshipEdge, RelationshipType } from "@opencg/shared";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { adminWrite } from "@/lib/admin-write";
import { ConfirmDialog } from "./ConfirmDialog";
import { EditTypeDialog } from "./EditTypeDialog";
import { RelationshipTypeBadge } from "./RelationshipTypeBadge";

const JSON_HEADERS = { "content-type": "application/json" };

export function CandidateEdgeRow({
  edge,
  evidenceEntityIds = [],
  vocabulary = [],
}: {
  edge: RelationshipEdge;
  evidenceEntityIds?: string[];
  vocabulary?: readonly RelationshipType[];
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [editing, setEditing] = useState(false);
  async function write(url: string, init: RequestInit, action: string, success: string): Promise<boolean> {
    setBusy(true);
    try {
      const result = await adminWrite(url, init, { action, success });
      if (result.ok) router.refresh();
      return result.ok;
    } finally {
      setBusy(false);
    }
  }
  function transition(name: "promote" | "demote") {
    return write(
      `/api/proxy/graph/edges/${edge.edge_id}/${name}`,
      { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ reason: "admin review" }) },
      `${name} this relationship`,
      name === "promote" ? "Relationship promoted" : "Relationship demoted",
    );
  }
  async function remove(reason = "admin review") {
    await write(
      `/api/proxy/graph/edges/${edge.edge_id}`,
      { method: "DELETE", headers: JSON_HEADERS, body: JSON.stringify({ reason }) },
      "tombstone this relationship",
      "Relationship deleted",
    );
    setConfirming(false);
  }
  return (
    <div className="grid grid-cols-[130px_1fr_80px_auto] items-center gap-3 border-b px-2 py-2.5 text-sm">
      <RelationshipTypeBadge type={edge.type} />
      <span>
        {edge.from_concept_id} → {edge.to_concept_id}
        <br />
        {evidenceEntityIds.map((id) => (
          <a key={id} href={`/entities/${id}`} className="mr-2 text-primary underline-offset-4 hover:underline">
            evidence
          </a>
        ))}
      </span>
      <span className="text-muted-foreground">{edge.confidence.toFixed(2)}</span>
      <span className="flex gap-1.5">
        <Button size="sm" disabled={busy} onClick={() => transition("promote")}>Promote</Button>
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => transition("demote")}>Demote</Button>
        <Button size="sm" variant="outline" disabled={busy} onClick={() => setEditing(true)}>Edit</Button>
        <Button size="sm" variant="destructive" disabled={busy} onClick={() => setConfirming(true)}>Delete</Button>
      </span>
      <EditTypeDialog
        open={editing}
        onOpenChange={setEditing}
        edgeId={edge.edge_id}
        currentType={edge.type}
        fromName={edge.from_concept_id}
        toName={edge.to_concept_id}
        vocabulary={vocabulary}
        onSaved={() => router.refresh()}
      />
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Delete this relationship?"
        description={`The ${edge.type} relationship ${edge.from_concept_id} → ${edge.to_concept_id} is tombstoned and leaves the candidate queue. You can't undo this from the admin UI.`}
        confirmLabel="Delete"
        reason={{ defaultValue: "admin review" }}
        busy={busy}
        onConfirm={(reason) => void remove(reason)}
      />
    </div>
  );
}
