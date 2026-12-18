"use client";

import type { ConceptKind, EdgeState } from "@opencg/shared";
import { MoreHorizontal } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";

import { ConceptHierarchy } from "@/components/ConceptHierarchy";
import { ConceptRelations } from "@/components/ConceptRelations";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { KindPickerDialog } from "@/components/KindPickerDialog";
import { OwnerTextNotice } from "@/components/OwnerTextNotice";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { HierarchyItem, RelatedGroup } from "@/lib/ontology";
import {
  editConcept,
  type GraphWriteResult,
  patchEdge,
  removeEdge,
  setConceptKind,
  tombstoneConcept,
  transitionConcept,
  transitionEdge,
} from "@/lib/ontology-client";
import { usePageAction } from "@/lib/page-actions";

/** Refreshes the server components after a write, and after a `404` so the page says the item is gone. */
function useRefreshAfter() {
  const router = useRouter();
  return async function refreshAfter(write: Promise<GraphWriteResult>): Promise<GraphWriteResult> {
    const result = await write;
    if (result.ok || result.missing) router.refresh();
    return result;
  };
}

// --- the concept page's header --------------------------------------------

export interface ConceptActionsProps {
  concept: { concept_id: string; name: string; description?: string | null; aliases: readonly string[]; state: EdgeState; kind_id?: string | null };
  /** Every kind the caller can see. */
  kinds: readonly ConceptKind[];
}

type Dialog_ = "kind" | "edit" | "tombstone" | null;

/** Assign kind, Edit and the state menu; the palette's concept page actions open the same dialogs. */
export function ConceptActions({ concept, kinds }: ConceptActionsProps) {
  const router = useRouter();
  const refreshAfter = useRefreshAfter();
  const [dialog, setDialog] = useState<Dialog_>(null);
  const [busy, setBusy] = useState(false);
  const id = concept.concept_id;

  usePageAction("concept-assign-kind", () => setDialog("kind"));
  usePageAction("concept-edit-definition", () => setDialog("edit"));

  const close = (open: boolean) => {
    if (!open) setDialog(null);
  };

  return (
    <div className="flex items-center gap-2">
      <Button size="sm" variant="outline" onClick={() => setDialog("kind")}>
        Assign kind
      </Button>
      <Button size="sm" variant="outline" onClick={() => setDialog("edit")}>
        Edit
      </Button>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="icon" className="h-8 w-8" aria-label={`More actions for ${concept.name}`}>
            <MoreHorizontal aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {concept.state === "candidate" ? (
            <DropdownMenuItem onSelect={() => void refreshAfter(transitionConcept(id, "promote"))}>Promote</DropdownMenuItem>
          ) : null}
          {concept.state === "confirmed" ? (
            <DropdownMenuItem onSelect={() => void refreshAfter(transitionConcept(id, "demote"))}>Demote</DropdownMenuItem>
          ) : null}
          <DropdownMenuItem onSelect={() => setDialog("tombstone")}>Tombstone…</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {dialog === "kind" ? (
        <KindPickerDialog
          open
          onOpenChange={close}
          title={`Assign a kind to ${concept.name}`}
          description="Pick the kind this concept belongs to, or no kind."
          kinds={kinds}
          allowNone
          noneLabel="No kind"
          currentKindId={concept.kind_id ?? null}
          onPick={(kindId) => {
            setDialog(null);
            void refreshAfter(setConceptKind(id, kindId));
          }}
        />
      ) : null}
      {dialog === "edit" ? (
        <ConceptEditDialog
          concept={concept}
          onOpenChange={close}
          onSubmit={(changes) => refreshAfter(editConcept(id, changes))}
        />
      ) : null}
      {dialog === "tombstone" ? (
        <ConfirmDialog
          open
          onOpenChange={close}
          title={`Tombstone ${concept.name}?`}
          description="The concept stops appearing in lists and search. Its history stays."
          confirmLabel="Tombstone concept"
          busy={busy}
          onConfirm={async () => {
            setBusy(true);
            const result = await refreshAfter(tombstoneConcept(id));
            setBusy(false);
            setDialog(null);
            if (result.ok) router.push("/ontology");
          }}
        />
      ) : null}
    </div>
  );
}

function ConceptEditDialog({
  concept,
  onOpenChange,
  onSubmit,
}: {
  concept: ConceptActionsProps["concept"];
  onOpenChange: (open: boolean) => void;
  onSubmit: (changes: { description: string; aliases: string[] }) => Promise<GraphWriteResult>;
}) {
  const ids = useId();
  const [description, setDescription] = useState(concept.description ?? "");
  const [aliases, setAliases] = useState(concept.aliases.join(", "));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    setBusy(true);
    setError(null);
    const list = aliases.split(",").map((a) => a.trim()).filter(Boolean);
    const result = await onSubmit({ description: description.trim(), aliases: list });
    setBusy(false);
    if (result.ok) onOpenChange(false);
    else setError(result.message);
  }

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit {concept.name}</DialogTitle>
          <DialogDescription>Change the definition and the other names for this concept.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${ids}-definition`} className="text-sm font-medium">
            Definition
          </label>
          <textarea
            id={`${ids}-definition`}
            rows={4}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            className="rounded-md border border-input bg-background px-3 py-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${ids}-aliases`} className="text-sm font-medium">
            Aliases, separated by commas
          </label>
          <Input id={`${ids}-aliases`} value={aliases} onChange={(event) => setAliases(event.target.value)} />
        </div>
        <OwnerTextNotice field="concept" />
        {error ? (
          <p role="alert" className="text-sm text-danger-fg">
            {error}
          </p>
        ) : null}
        <DialogFooter className="gap-2 sm:gap-0">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={busy} onClick={() => void submit()}>
            {busy ? "Saving…" : "Save"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// --- the Broader, Narrower and Related row menus (design D6) ----------------

function RetypeDialog({
  types,
  current,
  onOpenChange,
  onSubmit,
}: {
  types: readonly string[];
  current: string;
  onOpenChange: (open: boolean) => void;
  onSubmit: (type: string) => Promise<GraphWriteResult>;
}) {
  const id = useId();
  const choices = types.filter((t) => t !== current);
  const [type, setType] = useState(choices[0] ?? "");
  const [busy, setBusy] = useState(false);
  async function submit() {
    setBusy(true);
    const result = await onSubmit(type);
    setBusy(false);
    if (result.ok) onOpenChange(false);
  }
  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Change relationship type</DialogTitle>
          <DialogDescription>This relationship is now “{current}”. Pick its new type.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={id} className="text-sm font-medium">
            Relationship type
          </label>
          <Select value={type} onValueChange={setType}>
            <SelectTrigger id={id}>
              <SelectValue placeholder="Choose a type" />
            </SelectTrigger>
            <SelectContent>
              {choices.map((t) => (
                <SelectItem key={t} value={t}>
                  {t}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <DialogFooter className="gap-2 sm:gap-0">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={busy || !type} onClick={() => void submit()}>
            {busy ? "Saving…" : "Save"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export interface RelationshipSectionsProps {
  conceptId: string;
  broader: readonly HierarchyItem[];
  narrower: readonly HierarchyItem[];
  related: readonly RelatedGroup[];
  hasBroaderType: boolean;
  /** The relationship vocabulary's names, for re-typing. */
  types: readonly string[];
}

/** Broader, Narrower and Related with a menu on each row that edits its relationship. */
export function RelationshipSections({ conceptId, broader, narrower, related, hasBroaderType, types }: RelationshipSectionsProps) {
  const refreshAfter = useRefreshAfter();
  const [retype, setRetype] = useState<HierarchyItem | null>(null);

  function menu(item: HierarchyItem) {
    const edge = item.edge;
    if (!edge) return null;
    const peer = item.peer;
    const label = `Actions for the relationship with ${peer.name}`;
    // An edge runs from the narrower concept to the broader one (D6).
    const makeBroader = () => refreshAfter(patchEdge(edge.edge_id, { type: "broader", from_concept_id: conceptId, to_concept_id: peer.concept_id }));
    const makeNarrower = () => refreshAfter(patchEdge(edge.edge_id, { type: "broader", from_concept_id: peer.concept_id, to_concept_id: conceptId }));
    const isBroader = edge.type === "broader";
    return (
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon" className="h-6 w-6" aria-label={label}>
            <MoreHorizontal aria-hidden className="h-4 w-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {item.state === "candidate" ? <DropdownMenuItem onSelect={() => void refreshAfter(transitionEdge(edge.edge_id, "promote"))}>Promote</DropdownMenuItem> : null}
          {item.state === "confirmed" ? <DropdownMenuItem onSelect={() => void refreshAfter(transitionEdge(edge.edge_id, "demote"))}>Demote</DropdownMenuItem> : null}
          {hasBroaderType && !isBroader ? (
            <>
              <DropdownMenuItem onSelect={() => void makeBroader()}>Make {peer.name} broader</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void makeNarrower()}>Make {peer.name} narrower</DropdownMenuItem>
            </>
          ) : null}
          {isBroader ? (
            <DropdownMenuItem
              onSelect={() =>
                void refreshAfter(patchEdge(edge.edge_id, { from_concept_id: edge.to_concept_id, to_concept_id: edge.from_concept_id }))
              }
            >
              Flip direction
            </DropdownMenuItem>
          ) : null}
          <DropdownMenuItem onSelect={() => setRetype(item)}>Change type…</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void refreshAfter(removeEdge(edge.edge_id))}>Remove</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    );
  }

  return (
    <>
      <ConceptHierarchy broader={broader} narrower={narrower} hasBroaderType={hasBroaderType} renderMenu={menu} />
      <ConceptRelations groups={related} renderMenu={menu} />
      {retype?.edge ? (
        <RetypeDialog
          types={types}
          current={retype.edge.type}
          onOpenChange={(open) => {
            if (!open) setRetype(null);
          }}
          onSubmit={(type) => refreshAfter(patchEdge(retype.edge!.edge_id, { type }))}
        />
      ) : null}
    </>
  );
}
