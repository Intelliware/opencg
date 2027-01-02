"use client";

import type { CandidateAlias, ConceptKind } from "@opencg/shared";
import { MoreHorizontal } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { CandidateAliasRow } from "@/components/CandidateAliasRow";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { KindEditDialog, type KindWriteResult } from "@/components/KindEditDialog";
import { KindMergeDialog } from "@/components/KindMergeDialog";
import { KindPickerDialog } from "@/components/KindPickerDialog";
import { KindReviewRow } from "@/components/KindReviewRow";
import { LineageDisclosure } from "@/components/LineageDisclosure";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import {
  confirmKind,
  fetchLineage,
  type GraphWriteResult,
  mergeKind,
  patchKind,
  promoteAlias,
  rejectAlias,
  rejectKind,
} from "@/lib/ontology-client";
import { usePageAction } from "@/lib/page-actions";

type Dialog = { type: "rename" | "definition" | "parent" | "merge" | "reject"; kindId: string };

const toDialogResult = (result: GraphWriteResult): KindWriteResult => (result.ok ? { ok: true } : { ok: false, message: result.message });

export interface KindActionsOptions {
  /** After a rejected kind is gone: the kind page leaves for the review list. */
  onRejected?: () => void;
}

/**
 * Every kind write and the dialogs they open (design D8), for one kind page or
 * a list of review rows. `kinds` is every kind the caller can see, for the
 * parent picker and the merge target. Each write refreshes the server
 * components, and so does a `404`: the item is gone or hidden, and the page
 * should say so.
 */
export function useKindActions(kinds: readonly ConceptKind[], options: KindActionsOptions = {}) {
  const router = useRouter();
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function run(kindId: string, write: () => Promise<GraphWriteResult>, after?: () => void) {
    setBusy(kindId);
    try {
      const result = await write();
      if (result.ok) after?.();
      if (result.ok || result.missing) router.refresh();
      return result;
    } finally {
      setBusy(null);
    }
  }

  const open = (type: Dialog["type"]) => (kindId: string) => setDialog({ type, kindId });

  const actions = {
    confirm: (kindId: string) => void run(kindId, () => confirmKind(kindId)),
    reject: open("reject"),
    rename: open("rename"),
    editDefinition: open("definition"),
    changeParent: open("parent"),
    merge: open("merge"),
    promoteAlias: (kindId: string, labelId: string) => void run(kindId, () => promoteAlias(kindId, labelId)),
    rejectAlias: (kindId: string, labelId: string) => void run(kindId, () => rejectAlias(kindId, labelId)),
  };

  const target = dialog ? kinds.find((k) => k.kind_id === dialog.kindId) : undefined;
  const close = (next: boolean) => {
    if (!next) setDialog(null);
  };

  const dialogs = target ? (
    <>
      {dialog?.type === "rename" || dialog?.type === "definition" ? (
        <KindEditDialog
          open
          onOpenChange={close}
          mode={dialog.type}
          kind={target}
          onSubmit={async (value) =>
            toDialogResult(await run(target.kind_id, () => patchKind(target.kind_id, dialog.type === "rename" ? { name: value } : { definition: value })))
          }
        />
      ) : null}
      {dialog?.type === "parent" ? (
        <KindPickerDialog
          open
          onOpenChange={close}
          title={`Change the parent of ${target.name}`}
          description="Pick the kind this one sits under, or no parent to make it a top-level kind."
          kinds={kinds}
          excludeKindId={target.kind_id}
          allowNone
          noneLabel="No parent"
          currentKindId={target.parent_kind_id ?? null}
          currentLabel="Current parent"
          onPick={(parentId) => {
            setDialog(null);
            void run(target.kind_id, () => patchKind(target.kind_id, { parent_kind_id: parentId }, false));
          }}
        />
      ) : null}
      {dialog?.type === "merge" ? (
        <KindMergeDialog
          open
          onOpenChange={close}
          kind={target}
          kinds={kinds}
          onMerge={async (intoId) =>
            toDialogResult(await run(target.kind_id, () => mergeKind(target.kind_id, intoId), () => router.push(`/ontology/kinds/${encodeURIComponent(intoId)}`)))
          }
        />
      ) : null}
      {dialog?.type === "reject" ? (
        <ConfirmDialog
          open
          onOpenChange={close}
          title={`Reject ${target.name}?`}
          description="The kind is removed. Induction won't propose it again."
          confirmLabel="Reject kind"
          busy={busy === target.kind_id}
          onConfirm={() =>
            void run(target.kind_id, () => rejectKind(target.kind_id), () => {
              setDialog(null);
              options.onRejected?.();
            })
          }
        />
      ) : null}
    </>
  ) : null;

  return { actions, dialogs, busy };
}

/** The review list: every row gets the writes. */
export function KindReviewList({
  kinds,
  allKinds,
  examples,
}: {
  kinds: readonly ConceptKind[];
  /** Every kind the caller can see, whatever tab is open. */
  allKinds: readonly ConceptKind[];
  examples: readonly (readonly { concept_id: string; name: string }[])[];
}) {
  const { actions, dialogs, busy } = useKindActions(allKinds);
  return (
    <>
      <ul className="space-y-3">
        {kinds.map((kind, index) => (
          <li key={kind.kind_id}>
            <KindReviewRow
              kind={kind}
              examples={examples[index]}
              busy={busy === kind.kind_id}
              onConfirm={actions.confirm}
              onReject={actions.reject}
              onRename={actions.rename}
              onEditDefinition={actions.editDefinition}
              onChangeParent={actions.changeParent}
              onMerge={actions.merge}
              onPromoteAlias={(labelId) => actions.promoteAlias(kind.kind_id, labelId)}
              onRejectAlias={(labelId) => actions.rejectAlias(kind.kind_id, labelId)}
            />
          </li>
        ))}
      </ul>
      {dialogs}
    </>
  );
}

/** The kind page's header actions, which the palette's page actions share. */
export function KindPageActions({ kind, kinds }: { kind: ConceptKind; kinds: readonly ConceptKind[] }) {
  const router = useRouter();
  const known = kinds.some((k) => k.kind_id === kind.kind_id) ? kinds : [...kinds, kind];
  const { actions, dialogs, busy } = useKindActions(known, { onRejected: () => router.push("/ontology/kinds") });
  const id = kind.kind_id;
  const candidate = kind.state === "candidate";

  // Registered here, next to the dialogs they open.
  usePageAction("kind-confirm", candidate ? () => actions.confirm(id) : null);
  usePageAction("kind-rename", () => actions.rename(id));
  usePageAction("kind-change-parent", () => actions.changeParent(id));
  usePageAction("kind-merge", () => actions.merge(id));

  return (
    <div className="flex items-center gap-2">
      {candidate ? (
        <>
          <Button size="sm" disabled={busy === id} onClick={() => actions.confirm(id)}>
            Confirm
          </Button>
          <Button size="sm" variant="outline" disabled={busy === id} onClick={() => actions.reject(id)}>
            Reject
          </Button>
        </>
      ) : null}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="icon" className="h-8 w-8" aria-label={`More actions for ${kind.name}`}>
            <MoreHorizontal aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => actions.rename(id)}>Rename…</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => actions.editDefinition(id)}>Edit definition…</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => actions.changeParent(id)}>Change parent…</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => actions.merge(id)}>Merge into…</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {dialogs}
    </div>
  );
}

/**
 * The kind page's candidate aliases, with Promote and Reject, and a
 * "Where this came from" disclosure per alias. Only a candidate alias carries
 * a label ID on the wire, so only it has its own disclosure.
 */
export function KindCandidateAliases({ kind, aliases }: { kind: ConceptKind; aliases: readonly CandidateAlias[] }) {
  const { actions, busy } = useKindActions([kind]);
  if (!aliases.length) return <p className="text-sm text-fg-muted">No candidate aliases to show</p>;
  return (
    <div className="divide-y">
      {aliases.map((alias) => (
        <div key={alias.label_id} className="py-1">
          <CandidateAliasRow
            alias={alias}
            busy={busy === kind.kind_id}
            onPromote={(labelId) => actions.promoteAlias(kind.kind_id, labelId)}
            onReject={(labelId) => actions.rejectAlias(kind.kind_id, labelId)}
          />
          <LineageDisclosure label={`Where the alias ${alias.value} came from`} load={() => fetchLineage("kind_label", alias.label_id)} />
        </div>
      ))}
    </div>
  );
}
