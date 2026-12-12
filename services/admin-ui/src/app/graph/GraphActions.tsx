"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { adminWrite } from "@/lib/admin-write";

/** Write through the graph proxy; true only on a 2xx (adminWrite reports the rest). */
async function send(path: string, method: string, body: object, action: string, success: string): Promise<boolean> {
  const result = await adminWrite(
    `/api/proxy/graph/${path}`,
    { method, headers: { "content-type": "application/json" }, body: JSON.stringify(body) },
    { action, success },
  );
  return result.ok;
}

export function ConceptActions({
  conceptId,
  layout = "row",
}: {
  conceptId: string;
  layout?: "row" | "menu";
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const menu = layout === "menu";
  const wrapClass = menu ? "flex flex-col gap-1" : "mb-3 flex gap-2";
  const btnClass = menu ? "w-full justify-start" : undefined;
  async function run(write: () => Promise<boolean>): Promise<boolean> {
    setBusy(true);
    try {
      return await write();
    } finally {
      setBusy(false);
    }
  }
  async function transition(action: "promote" | "demote") {
    const ok = await run(() =>
      send(
        `concepts/${conceptId}/${action}`,
        "POST",
        { reason: "admin review" },
        `${action} this concept`,
        action === "promote" ? "Concept promoted" : "Concept demoted",
      ),
    );
    if (ok) router.refresh();
  }
  async function tombstone(reason = "admin review") {
    const ok = await run(() =>
      send(`concepts/${conceptId}`, "DELETE", { reason }, "tombstone this concept", "Concept tombstoned"),
    );
    setConfirming(false);
    if (!ok) return;
    router.push("/graph");
    router.refresh();
  }
  async function merge() {
    const raw = window.prompt("Comma-separated concept IDs to merge into this concept");
    const fromIds = raw?.split(",").map((item) => item.trim()).filter(Boolean);
    if (!fromIds?.length) return;
    const ok = await run(() =>
      send(
        "concepts/merge",
        "POST",
        { into_id: conceptId, from_ids: fromIds, reason: "admin merge" },
        "merge concepts",
        "Concepts merged",
      ),
    );
    if (ok) router.refresh();
  }
  return (
    <div className={wrapClass}>
      <Button size="sm" className={btnClass} disabled={busy} onClick={() => transition("promote")}>Promote</Button>
      <Button size="sm" variant="secondary" className={btnClass} disabled={busy} onClick={() => transition("demote")}>Demote</Button>
      <Button size="sm" variant="outline" className={btnClass} disabled={busy} onClick={merge}>Merge into…</Button>
      <Button size="sm" variant="destructive" className={btnClass} disabled={busy} onClick={() => setConfirming(true)}>Tombstone</Button>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Tombstone this concept?"
        description={`Concept ${conceptId} is tombstoned and leaves the graph. You can't undo this from the admin UI.`}
        confirmLabel="Tombstone"
        reason={{ defaultValue: "admin review" }}
        busy={busy}
        onConfirm={(reason) => void tombstone(reason)}
      />
    </div>
  );
}

export function VocabCreateForm() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    try {
      const ok = await send(
        "vocab",
        "POST",
        { name: name.trim(), description },
        "create a relationship type",
        "Relationship type added",
      );
      if (!ok) return;
    } finally {
      setBusy(false);
    }
    setName("");
    setDescription("");
    router.refresh();
  }
  return (
    <form onSubmit={submit} className="mb-3 flex flex-wrap gap-2">
      <Input aria-label="Relationship name" value={name} onChange={(event) => setName(event.target.value)} placeholder="relationship_name" className="w-full sm:max-w-xs" />
      <Input aria-label="Relationship description" value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Description" className="w-full sm:max-w-sm" />
      <Button type="submit" variant="secondary" disabled={busy}>Add type</Button>
    </form>
  );
}
