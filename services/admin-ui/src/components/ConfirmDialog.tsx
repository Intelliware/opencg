"use client";

import { useId, useRef, useState } from "react";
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

export interface ConfirmDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** A question naming the change, e.g. "Delete this relationship?". */
  title: string;
  /** What will change, and whether it can be undone. */
  description: string;
  /** The destructive button's label, e.g. "Delete". */
  confirmLabel: string;
  /** Offer an optional reason; an empty field sends `defaultValue`. */
  reason?: { defaultValue: string };
  /** Disables the confirm button while the write is in flight. */
  busy?: boolean;
  /** Called with the typed reason (or its default), or undefined without a reason field. */
  onConfirm: (reason?: string) => void;
}

/** A second, deliberate step before a destructive admin action. */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  reason,
  busy = false,
  onConfirm,
}: ConfirmDialogProps) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  const reasonId = useId();
  const [reasonText, setReasonText] = useState("");
  const [wasOpen, setWasOpen] = useState(open);

  // Each opening starts with an empty reason (state adjusted during render).
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) setReasonText("");
  }

  function submit() {
    if (busy) return;
    onConfirm(reason ? reasonText.trim() || reason.defaultValue : undefined);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        role="alertdialog"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          cancelRef.current?.focus();
        }}
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {reason ? (
          <div className="flex flex-col gap-1.5">
            <label htmlFor={reasonId} className="text-sm font-medium">
              Reason (recorded in the audit log)
            </label>
            <Input
              id={reasonId}
              value={reasonText}
              placeholder={reason.defaultValue}
              onChange={(event) => setReasonText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  submit();
                }
              }}
            />
          </div>
        ) : null}
        <DialogFooter className="gap-2 sm:gap-0">
          <Button ref={cancelRef} variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="destructive" disabled={busy} onClick={submit}>
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
