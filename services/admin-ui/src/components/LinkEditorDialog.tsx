"use client";

import type { ConceptLink, LinkType } from "@opencg/shared";
import { useId, useRef, useState } from "react";

import { EntityTargetPicker, type EntityLoader, type ShortlistEntity } from "@/components/EntityTargetPicker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export interface LinkPayload {
  link_type: string;
  entity_id?: string | null;
  target_iri?: string | null;
  label?: string | null;
}

export type LinkSubmitResult = { ok: true } | { ok: false; status: number; message?: string };

export interface LinkEditorDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: "create" | "edit";
  linkTypes: readonly LinkType[];
  initial?: ConceptLink;
  shortlist?: readonly ShortlistEntity[];
  loadEntity?: EntityLoader;
  onSubmit: (payload: LinkPayload) => Promise<LinkSubmitResult>;
}

export function isHttpsIri(value: string): boolean {
  try {
    return new URL(value.trim()).protocol === "https:";
  } catch {
    return false;
  }
}

export function linkErrorMessage(result: { status: number; message?: string }): string {
  if (result.status === 409) return "A link of this type to this target already exists.";
  if (result.status === 422) return result.message || "The link needs exactly one target.";
  return result.message || "The link could not be saved. Try again.";
}

type Target = "entity" | "iri";

export function LinkEditorDialog({ open, onOpenChange, mode, linkTypes, initial, shortlist, loadEntity, onSubmit }: LinkEditorDialogProps) {
  const ids = useId();
  const firstRef = useRef<HTMLElement | null>(null);
  const available = linkTypes.filter((t) => !t.deprecated_at);
  const [wasOpen, setWasOpen] = useState(false);
  const [linkType, setLinkType] = useState("");
  const [target, setTarget] = useState<Target>("entity");
  const [entityId, setEntityId] = useState<string | null>(null);
  const [iri, setIri] = useState("");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Each opening starts from the link being edited, or empty (state adjusted during render).
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setLinkType(initial?.link_type ?? available[0]?.name ?? "");
      setTarget(initial?.target_iri && !initial.entity_id ? "iri" : "entity");
      setEntityId(initial?.entity_id ?? null);
      setIri(initial?.target_iri ?? "");
      setLabel(initial?.label ?? "");
      setBusy(false);
      setError(null);
    }
  }

  const hasTarget = target === "entity" ? !!entityId : isHttpsIri(iri);
  const canSave = !!linkType && hasTarget && !busy;
  const trimmedLabel = label.trim() || null;

  async function submit() {
    if (!canSave) return;
    setBusy(true);
    setError(null);
    const payload: LinkPayload =
      target === "entity"
        ? { link_type: linkType, entity_id: entityId, target_iri: null, label: trimmedLabel }
        : { link_type: linkType, entity_id: null, target_iri: iri.trim(), label: trimmedLabel };
    const result = await onSubmit(payload);
    setBusy(false);
    if (result.ok) onOpenChange(false);
    else setError(linkErrorMessage(result));
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          firstRef.current?.focus();
        }}
      >
        <DialogHeader>
          <DialogTitle>{mode === "create" ? "Add a link" : "Edit link"}</DialogTitle>
          <DialogDescription>Link this concept to a document, a code file or an external resource.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <label htmlFor={`${ids}-type`} className="text-sm font-medium">
              Link type
            </label>
            <Select value={linkType} onValueChange={setLinkType}>
              <SelectTrigger id={`${ids}-type`} ref={(el) => { firstRef.current = el; }}>
                <SelectValue placeholder="Choose a link type" />
              </SelectTrigger>
              <SelectContent>
                {available.map((t) => (
                  <SelectItem key={t.name} value={t.name}>
                    {t.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <fieldset className="flex flex-col gap-2">
            <legend className="text-sm font-medium">Target</legend>
            <div className="flex flex-wrap gap-4">
              {(
                [
                  ["entity", "Document or code file"],
                  ["iri", "External resource"],
                ] as const
              ).map(([value, text]) => (
                <label key={value} className="flex min-h-6 items-center gap-2 text-sm">
                  <input type="radio" name={`${ids}-target`} className="h-4 w-4" checked={target === value} onChange={() => setTarget(value)} />
                  {text}
                </label>
              ))}
            </div>
            {target === "entity" ? (
              <EntityTargetPicker value={entityId} onChange={setEntityId} shortlist={shortlist} loadEntity={loadEntity} />
            ) : (
              <div className="flex flex-col gap-1.5">
                <label htmlFor={`${ids}-iri`} className="text-sm font-medium">
                  Web address (https)
                </label>
                <Input id={`${ids}-iri`} value={iri} inputMode="url" autoComplete="off" placeholder="https://example.com/policy" onChange={(e) => setIri(e.target.value)} />
                {iri && !isHttpsIri(iri) ? <p className="text-sm text-warning-fg">Enter an address that starts with https://</p> : null}
              </div>
            )}
          </fieldset>
          <div className="flex flex-col gap-1.5">
            <label htmlFor={`${ids}-label`} className="text-sm font-medium">
              Label (optional)
            </label>
            <Input id={`${ids}-label`} value={label} onChange={(e) => setLabel(e.target.value)} />
          </div>
          {error ? (
            <p role="alert" className="text-sm text-danger-fg">
              {error}
            </p>
          ) : null}
        </div>
        <DialogFooter className="gap-2 sm:gap-0">
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="button" disabled={!canSave} onClick={() => void submit()}>
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
