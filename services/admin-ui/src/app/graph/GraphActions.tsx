"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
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
