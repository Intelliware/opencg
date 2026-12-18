"use client";

import { useState } from "react";
import { X } from "lucide-react";
import { ConceptSearch } from "@/components/ConceptSearch";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { adminWrite } from "@/lib/admin-write";

interface Picked {
  id: string;
  name: string;
}

/** Pick concepts by name and merge them into `into`; their sources and relationships move onto it. */
export function ConceptPicker({
  open,
  onOpenChange,
  into,
  onMerged,
  initialPicked = [],
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  into: { id: string; name: string };
  onMerged: () => void;
  /** Start with concepts picked (stories). */
  initialPicked?: Picked[];
}) {
  const [picked, setPicked] = useState<Picked[]>(initialPicked);
  const [busy, setBusy] = useState(false);
  const [wasOpen, setWasOpen] = useState(open);

  // Each opening starts with nothing picked (state adjusted during render).
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) setPicked(initialPicked);
  }

  function add(id: string, name: string) {
    if (id === into.id || picked.some((p) => p.id === id)) return;
    setPicked((prev) => [...prev, { id, name }]);
  }

  async function merge() {
    setBusy(true);
    try {
      const result = await adminWrite(
        "/api/proxy/graph/concepts/merge",
        {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ into_id: into.id, from_ids: picked.map((p) => p.id), reason: "admin merge" }),
        },
        { action: "merge concepts", success: "Concepts merged" },
      );
      if (result.ok) {
        onOpenChange(false);
        onMerged();
      }
    } finally {
      setBusy(false);
    }
  }

  const count = picked.length;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Merge concepts into {into.name}</DialogTitle>
          <DialogDescription>
            The concepts you pick are tombstoned, and their sources, aliases and relationships move onto {into.name}.
          </DialogDescription>
        </DialogHeader>
        <ConceptSearch
          label="Find a concept to merge"
          inputClassName="w-full"
          onSelect={(id, concept) => add(id, concept.name)}
        />
        {count ? (
          <ul aria-label="Concepts to merge" className="flex flex-wrap gap-2">
            {picked.map((p) => (
              <li key={p.id} className="inline-flex items-center gap-1 rounded-md border bg-muted px-2 py-1 text-sm">
                {p.name}
                <button
                  type="button"
                  onClick={() => setPicked((prev) => prev.filter((x) => x.id !== p.id))}
                  className="rounded-sm text-fg-muted hover:text-fg"
                >
                  <X className="h-3.5 w-3.5" aria-hidden />
                  <span className="sr-only">Remove {p.name}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-fg-muted">Search for a concept by name to add it.</p>
        )}
        <DialogFooter className="gap-2 sm:gap-0">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={!count || busy} onClick={() => void merge()}>
            {count ? `Merge ${count} concept${count === 1 ? "" : "s"} into ${into.name}` : "Merge"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
