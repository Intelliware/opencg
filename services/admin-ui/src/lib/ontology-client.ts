// Browser-side calls for the ontology screens: every write goes through the
// graph proxy (design D11) and reports one result, so the dialogs and the page
// wrappers share the same wording for a missing item (D10).
import type { LineageResponse, LineageRow, LineageTargetKind } from "@opencg/shared";
import { toast } from "sonner";

import { adminWrite } from "@/lib/admin-write";

export type GraphNoun = "kind" | "concept" | "link" | "alias" | "relationship";

export type GraphWriteResult =
  | { ok: true; body: unknown }
  | { ok: false; status: number | null; message: string; missing: boolean };

export interface GraphWriteOptions {
  /** What the caller tried to do, used when the proxy gives no wording of its own. */
  action: string;
  noun: GraphNoun;
  success?: string;
  /** The caller shows the failure itself (a dialog's inline error), so no toast. */
  inline?: boolean;
}

/** The same text for a hidden item and a missing one. */
export const missingMessage = (noun: GraphNoun): string => `This ${noun} no longer exists.`;

const enc = encodeURIComponent;

/** Send one write through `/api/proxy/graph/...`. A 404 reads the same whether the item is hidden or gone. */
export async function graphWrite(path: string, method: string, body: object | undefined, opts: GraphWriteOptions): Promise<GraphWriteResult> {
  const result = await adminWrite(
    `/api/proxy/graph/${path}`,
    { method, headers: { "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) },
    { action: opts.action, success: opts.success, toastErrors: false },
  );
  if (result.ok) return { ok: true, body: result.body };
  const missing = result.status === 404;
  const message = missing ? missingMessage(opts.noun) : result.message;
  if (!opts.inline && result.kind !== "signin") toast.error(message);
  return { ok: false, status: result.status, message, missing };
}

const REASON = { reason: "admin review" };

// --- kinds -----------------------------------------------------------------

export const confirmKind = (kindId: string) =>
  graphWrite(`kinds/${enc(kindId)}/promote`, "POST", REASON, {
    action: "confirm this kind",
    noun: "kind",
    success: "Kind confirmed. Its candidate aliases still need review.",
  });

export const rejectKind = (kindId: string) =>
  graphWrite(`kinds/${enc(kindId)}`, "DELETE", REASON, { action: "reject this kind", noun: "kind", success: "Kind rejected" });

export const patchKind = (kindId: string, changes: { name?: string; definition?: string; parent_kind_id?: string | null }, inline = true) =>
  graphWrite(`kinds/${enc(kindId)}`, "PATCH", { ...changes, reason: "admin edit" }, { action: "edit this kind", noun: "kind", success: "Kind saved", inline });

export const mergeKind = (fromKindId: string, intoKindId: string) =>
  graphWrite("kinds/merge", "POST", { into_id: intoKindId, from_ids: [fromKindId], reason: "admin merge" }, {
    action: "merge kinds",
    noun: "kind",
    success: "Kinds merged",
    inline: true,
  });

export const promoteAlias = (kindId: string, labelId: string) =>
  graphWrite(`kinds/${enc(kindId)}/aliases/${enc(labelId)}/promote`, "POST", REASON, {
    action: "confirm this alias",
    noun: "alias",
    success: "Alias confirmed",
  });

export const rejectAlias = (kindId: string, labelId: string) =>
  graphWrite(`kinds/${enc(kindId)}/aliases/${enc(labelId)}`, "DELETE", REASON, {
    action: "reject this alias",
    noun: "alias",
    success: "Alias rejected",
  });

// --- concepts --------------------------------------------------------------

/** Assigns a kind, or clears it with `null`. */
export const setConceptKind = (conceptId: string, kindId: string | null) =>
  graphWrite(`concepts/${enc(conceptId)}`, "PATCH", { kind_id: kindId, reason: "admin edit" }, {
    action: "edit this concept",
    noun: "concept",
    success: kindId ? "Kind assigned" : "Kind cleared",
  });

export const editConcept = (conceptId: string, changes: { description?: string; aliases?: string[] }) =>
  graphWrite(`concepts/${enc(conceptId)}`, "PATCH", { ...changes, reason: "admin edit" }, {
    action: "edit this concept",
    noun: "concept",
    success: "Concept saved",
    inline: true,
  });

export const transitionConcept = (conceptId: string, action: "promote" | "demote") =>
  graphWrite(`concepts/${enc(conceptId)}/${action}`, "POST", REASON, {
    action: `${action} this concept`,
    noun: "concept",
    success: action === "promote" ? "Concept promoted" : "Concept demoted",
  });

export const tombstoneConcept = (conceptId: string) =>
  graphWrite(`concepts/${enc(conceptId)}`, "DELETE", REASON, { action: "tombstone this concept", noun: "concept", success: "Concept tombstoned" });

// --- relationships (the `broader` row menu, design D6) ---------------------

export const transitionEdge = (edgeId: string, action: "promote" | "demote") =>
  graphWrite(`edges/${enc(edgeId)}/${action}`, "POST", REASON, {
    action: `${action} this relationship`,
    noun: "relationship",
    success: action === "promote" ? "Relationship promoted" : "Relationship demoted",
  });

export const removeEdge = (edgeId: string) =>
  graphWrite(`edges/${enc(edgeId)}`, "DELETE", REASON, { action: "tombstone this relationship", noun: "relationship", success: "Relationship removed" });

/** Re-types a relationship, or flips its direction, through `PATCH /graph/edges/{id}`. */
export const patchEdge = (edgeId: string, changes: { type?: string; from_concept_id?: string; to_concept_id?: string }) =>
  graphWrite(`edges/${enc(edgeId)}`, "PATCH", { ...changes, reason: "admin edit" }, {
    action: "edit this relationship",
    noun: "relationship",
    success: "Relationship saved",
  });

// --- links -----------------------------------------------------------------

export interface LinkChanges {
  link_type: string;
  entity_id?: string | null;
  target_iri?: string | null;
  label?: string | null;
}

export const createLink = (conceptId: string, link: LinkChanges) =>
  graphWrite(`concepts/${enc(conceptId)}/links`, "POST", link, { action: "add a link", noun: "link", success: "Link added", inline: true });

export const editLink = (linkId: string, link: LinkChanges) =>
  graphWrite(`links/${enc(linkId)}`, "PATCH", { ...link, reason: "admin edit" }, { action: "edit this link", noun: "link", success: "Link saved", inline: true });

export const transitionLink = (linkId: string, action: "promote" | "demote") =>
  graphWrite(`links/${enc(linkId)}/${action}`, "POST", REASON, {
    action: action === "promote" ? "confirm this link" : "demote this link",
    noun: "link",
    success: action === "promote" ? "Link confirmed" : "Link demoted",
  });

export const removeLink = (linkId: string) =>
  graphWrite(`links/${enc(linkId)}`, "DELETE", REASON, { action: "remove this link", noun: "link", success: "Link removed" });

// --- lineage, on demand ----------------------------------------------------

/** Reads a target's lineage rows through the proxy; throws on any failure so a disclosure can say so. */
export async function fetchLineage(targetKind: LineageTargetKind, id: string): Promise<readonly LineageRow[]> {
  const res = await fetch(`/api/proxy/graph/lineage/${enc(targetKind)}/${enc(id)}`, { cache: "no-store" });
  // A hidden target reads the same as a missing one: no rows to show.
  if (res.status === 404) return [];
  if (!res.ok) throw new Error(`lineage ${res.status}`);
  return ((await res.json()) as LineageResponse).items;
}
