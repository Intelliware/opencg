"use client";

import type { ConceptLink, LinkType } from "@opencg/shared";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConceptLinkRow } from "@/components/ConceptLinkRow";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import type { ShortlistEntity } from "@/components/EntityTargetPicker";
import { LinkEditorDialog, type LinkPayload, type LinkSubmitResult } from "@/components/LinkEditorDialog";
import { Button } from "@/components/ui/button";
import { createLink, editLink, fetchLineage, type GraphWriteResult, removeLink, transitionLink } from "@/lib/ontology-client";
import { usePageAction } from "@/lib/page-actions";

export interface ConceptLinksProps {
  conceptId: string;
  links: readonly ConceptLink[];
  /** The linked documents' titles and source URIs, by entity ID. */
  targets: Readonly<Record<string, { title?: string | null; source_uri?: string | null }>>;
  linkTypes: readonly LinkType[];
  /** Documents in the concept's lineage, which this caller can see by construction. */
  shortlist: readonly ShortlistEntity[];
}

type Editor = { mode: "create" } | { mode: "edit"; link: ConceptLink } | null;

/** The Links section: links by type with their actions, and the "Add link" dialog. */
export function ConceptLinks({ conceptId, links, targets, linkTypes, shortlist }: ConceptLinksProps) {
  const router = useRouter();
  const [editor, setEditor] = useState<Editor>(null);
  const [removing, setRemoving] = useState<ConceptLink | null>(null);
  const [removeBusy, setRemoveBusy] = useState(false);

  usePageAction("concept-add-link", () => setEditor({ mode: "create" }));

  async function after(write: Promise<GraphWriteResult>): Promise<GraphWriteResult> {
    const result = await write;
    if (result.ok || result.missing) router.refresh();
    return result;
  }

  async function submit(payload: LinkPayload): Promise<LinkSubmitResult> {
    const result = await after(editor?.mode === "edit" ? editLink(editor.link.link_id, payload) : createLink(conceptId, payload));
    return result.ok ? { ok: true } : { ok: false, status: result.status ?? 0, message: result.message };
  }

  const byType = new Map<string, ConceptLink[]>();
  for (const link of links) byType.set(link.link_type, [...(byType.get(link.link_type) ?? []), link]);

  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <Button size="sm" variant="outline" onClick={() => setEditor({ mode: "create" })}>
          Add link
        </Button>
      </div>
      {links.length === 0 ? <p className="text-sm text-fg-muted">No links to show</p> : null}
      {[...byType.entries()].map(([type, group]) => (
        <div key={type}>
          <h3 className="mb-1 text-sm font-medium">{type}</h3>
          <ul className="divide-y rounded-md border px-2">
            {group.map((link) => (
              <li key={link.link_id}>
                <ConceptLinkRow
                  link={link}
                  target={link.entity_id ? targets[link.entity_id] : undefined}
                  onPromote={() => void after(transitionLink(link.link_id, "promote"))}
                  onReject={() => setRemoving(link)}
                  onDemote={() => void after(transitionLink(link.link_id, "demote"))}
                  onEdit={() => setEditor({ mode: "edit", link })}
                  onRemove={link.state === "candidate" ? undefined : () => setRemoving(link)}
                  loadLineage={() => fetchLineage("link", link.link_id)}
                />
              </li>
            ))}
          </ul>
        </div>
      ))}
      {editor ? (
        <LinkEditorDialog
          open
          onOpenChange={(open) => {
            if (!open) setEditor(null);
          }}
          mode={editor.mode}
          initial={editor.mode === "edit" ? editor.link : undefined}
          linkTypes={linkTypes}
          shortlist={shortlist}
          onSubmit={submit}
        />
      ) : null}
      {removing ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) setRemoving(null);
          }}
          title="Remove this link?"
          description="The link stops appearing on this concept. Its history stays."
          confirmLabel="Remove link"
          busy={removeBusy}
          onConfirm={async () => {
            setRemoveBusy(true);
            await after(removeLink(removing.link_id));
            setRemoveBusy(false);
            setRemoving(null);
          }}
        />
      ) : null}
    </div>
  );
}
