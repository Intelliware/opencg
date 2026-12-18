"use client";

import type { ConceptKind } from "@opencg/shared";
import { useRef, useState } from "react";
import { type KindWriteResult } from "@/components/KindEditDialog";
import { KindList } from "@/components/KindPickerDialog";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

export interface KindMergeDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  kind: Pick<ConceptKind, "kind_id" | "name">;
  kinds: readonly ConceptKind[];
  onMerge: (targetKindId: string) => Promise<KindWriteResult>;
}

/** Merge a kind into another. States what happens, and never how many concepts it touches. */
export function KindMergeDialog({ open, onOpenChange, kind, kinds, onMerge }: KindMergeDialogProps) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  const [target, setTarget] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wasOpen, setWasOpen] = useState(open);

  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setTarget(null);
      setError(null);
    }
  }

  const targetName = kinds.find((k) => k.kind_id === target)?.name;

  async function merge() {
    if (!target || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await onMerge(target);
      if (result.ok) onOpenChange(false);
      else setError(result.message ?? "The kinds weren't merged. Try again.");
    } catch {
      setError("The kinds weren't merged. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          cancelRef.current?.focus();
        }}
      >
        <DialogHeader>
          <DialogTitle>Merge {kind.name} into another kind</DialogTitle>
          <DialogDescription>
            Every concept of this kind moves to the target, this kind is removed, and its names become aliases of the
            target.
          </DialogDescription>
        </DialogHeader>
        <KindList
          kinds={kinds}
          excludeKindId={kind.kind_id}
          label="Find the target kind"
          autoFocus={false}
          currentKindId={target}
          currentLabel="Chosen"
          onPick={setTarget}
        />
        <p className="text-sm text-fg-muted" aria-live="polite">
          {targetName ? `Target: ${targetName}` : "Choose a target kind."}
        </p>
        {error ? (
          <p role="alert" className="text-sm text-danger-fg">
            {error}
          </p>
        ) : null}
        <DialogFooter className="gap-2 sm:gap-0">
          <Button ref={cancelRef} variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="destructive" disabled={!target || busy} onClick={() => void merge()}>
            {busy ? "Merging…" : "Merge"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
