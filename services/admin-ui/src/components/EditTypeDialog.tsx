"use client";

import type { RelationshipType } from "@opencg/shared";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { adminWrite } from "@/lib/admin-write";
import { relationshipPhrase } from "@/lib/relationship-phrases";
import { cn } from "@/lib/utils";

export interface EditTypeDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  edgeId: string;
  currentType: string;
  fromName: string;
  toName: string;
  vocabulary: readonly RelationshipType[];
  /** Called with the new type after the pipeline accepts it. */
  onSaved?: (type: string) => void;
}

/** Change a relationship's type to another active one in the vocabulary. */
export function EditTypeDialog({ open, onOpenChange, edgeId, currentType, fromName, toName, vocabulary, onSaved }: EditTypeDialogProps) {
  const name = useId();
  const [type, setType] = useState(currentType);
  const [busy, setBusy] = useState(false);
  const [wasOpen, setWasOpen] = useState(open);

  // Each opening starts from the current type (state adjusted during render).
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) setType(currentType);
  }

  const types = vocabulary.filter((t) => !t.deprecated_at || t.name === currentType);

  async function save() {
    if (busy || type === currentType) return;
    setBusy(true);
    try {
      const result = await adminWrite(
        `/api/proxy/graph/edges/${edgeId}`,
        { method: "PATCH", headers: { "content-type": "application/json" }, body: JSON.stringify({ type, reason: "admin edit" }) },
        { action: "change this relationship's type", success: "Relationship type changed" },
      );
      if (result.ok) {
        onOpenChange(false);
        onSaved?.(type);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Change the relationship type</DialogTitle>
          <DialogDescription>
            {fromName} {relationshipPhrase(type)} {toName}.
          </DialogDescription>
        </DialogHeader>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
          className="space-y-4"
        >
          <fieldset>
            <legend className="mb-2 text-sm font-medium">Relationship type</legend>
            <div className="max-h-72 space-y-1 overflow-y-auto">
              {types.map((t) => (
                <label
                  key={t.name}
                  className={cn(
                    "flex cursor-pointer items-start gap-2 rounded-md border px-3 py-2 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring",
                    type === t.name ? "border-border-strong bg-accent" : "border-border",
                  )}
                >
                  <input
                    type="radio"
                    name={name}
                    value={t.name}
                    checked={type === t.name}
                    onChange={() => setType(t.name)}
                    className="mt-1 accent-brand"
                  />
                  <span>
                    <span className="font-medium">{t.name}</span>
                    {t.name === currentType ? <span className="text-fg-muted"> (current)</span> : null}
                    {t.description ? <span className="block text-fg-muted">{t.description}</span> : null}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <DialogFooter className="gap-2 sm:gap-0">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy || type === currentType}>
              Change type
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
