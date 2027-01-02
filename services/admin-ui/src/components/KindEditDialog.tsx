"use client";

import type { ConceptKind } from "@opencg/shared";
import { useId, useState } from "react";
import { OwnerTextNotice } from "@/components/OwnerTextNotice";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

export type KindWriteResult = { ok: true } | { ok: false; message?: string };

export interface KindEditDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: "rename" | "definition";
  kind: Pick<ConceptKind, "name" | "definition">;
  onSubmit: (value: string) => Promise<KindWriteResult>;
}

/** Rename a kind or edit its definition. */
export function KindEditDialog({ open, onOpenChange, mode, kind, onSubmit }: KindEditDialogProps) {
  const rename = mode === "rename";
  const initial = (rename ? kind.name : kind.definition) ?? "";
  const fieldId = useId();
  const errorId = useId();
  const [value, setValue] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wasOpen, setWasOpen] = useState(open);

  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setValue(initial);
      setError(null);
    }
  }

  const trimmed = value.trim();
  const disabled = busy || trimmed === initial.trim() || (rename && trimmed === "");

  async function submit() {
    if (disabled) return;
    setBusy(true);
    setError(null);
    try {
      const result = await onSubmit(trimmed);
      if (result.ok) onOpenChange(false);
      else setError(result.message ?? "The change wasn't saved. Try again.");
    } catch {
      setError("The change wasn't saved. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const label = rename ? "Kind name" : "Kind definition";
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{rename ? `Rename ${kind.name}` : `Edit definition of ${kind.name}`}</DialogTitle>
          <DialogDescription>
            {rename ? "The old name becomes an alias of this kind." : "Say what belongs in this kind."}
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={fieldId} className="text-sm font-medium">
            {label}
          </label>
          {rename ? (
            <Input
              id={fieldId}
              value={value}
              aria-describedby={error ? errorId : undefined}
              onChange={(event) => setValue(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  void submit();
                }
              }}
            />
          ) : (
            <textarea
              id={fieldId}
              rows={4}
              value={value}
              aria-describedby={error ? errorId : undefined}
              onChange={(event) => setValue(event.target.value)}
              className="rounded-md border border-input bg-background px-3 py-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            />
          )}
        </div>
        <OwnerTextNotice field={rename ? "kind-name" : "kind-definition"} />
        {error ? (
          <p id={errorId} role="alert" className="text-sm text-danger-fg">
            {error}
          </p>
        ) : null}
        <DialogFooter className="gap-2 sm:gap-0">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={disabled} onClick={() => void submit()}>
            {busy ? "Saving…" : "Save"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
