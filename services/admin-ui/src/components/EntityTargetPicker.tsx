"use client";

import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export interface PickerEntity {
  entity_id: string;
  title?: string | null;
  source_uri?: string | null;
  classification?: string | null;
}

export type EntityLookup = { status: "ok"; entity: PickerEntity } | { status: "missing" } | { status: "error" };

export type EntityLoader = (entityId: string) => Promise<EntityLookup>;

export interface ShortlistEntity {
  entity_id: string;
  title?: string | null;
  source_uri?: string | null;
}

export const MISSING_DOCUMENT = "No document with this ID";

/** Reads through the existing entity proxy. A hidden document reads as missing. */
export const defaultEntityLoader: EntityLoader = async (entityId) => {
  try {
    const res = await fetch(`/api/proxy/entities/${encodeURIComponent(entityId)}`, { cache: "no-store" });
    if (res.status === 404 || res.status === 403) return { status: "missing" };
    if (!res.ok) return { status: "error" };
    const body = (await res.json()) as Partial<PickerEntity>;
    return {
      status: "ok",
      entity: {
        entity_id: body.entity_id ?? entityId,
        title: body.title ?? null,
        source_uri: body.source_uri ?? null,
        classification: body.classification ?? null,
      },
    };
  } catch {
    return { status: "error" };
  }
};

export interface EntityTargetPickerProps {
  /** The chosen entity ID, or null. */
  value: string | null;
  onChange: (entityId: string | null) => void;
  /** Documents from the concept's lineage. */
  shortlist?: readonly ShortlistEntity[];
  loadEntity?: EntityLoader;
  /** Dialogs pass a ref so the first field takes focus on open. */
  firstFieldRef?: React.Ref<HTMLInputElement>;
}

type Preview =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ok"; entity: PickerEntity }
  | { state: "missing" }
  | { state: "error" };

/** Lineage shortlist as radios, plus a pasted entity ID that must preview before it counts. */
export function EntityTargetPicker({ value, onChange, shortlist = [], loadEntity = defaultEntityLoader, firstFieldRef }: EntityTargetPickerProps) {
  const name = useId();
  const pasteId = useId();
  const [pasted, setPasted] = useState("");
  const [preview, setPreview] = useState<Preview>({ state: "idle" });

  async function runPreview() {
    const id = pasted.trim();
    if (!id) return;
    setPreview({ state: "loading" });
    const result = await loadEntity(id);
    if (result.status === "ok") {
      setPreview({ state: "ok", entity: result.entity });
      onChange(result.entity.entity_id);
    } else {
      setPreview({ state: result.status });
      onChange(null);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <fieldset className="flex flex-col gap-1">
        <legend className="text-sm font-medium">Documents this concept came from</legend>
        {shortlist.length === 0 ? (
          <p className="text-sm text-fg-muted">No documents to show</p>
        ) : (
          shortlist.map((doc, i) => {
            const id = `${name}-${doc.entity_id}`;
            return (
              <div key={doc.entity_id} className="flex min-h-6 items-start gap-2">
                <input
                  ref={i === 0 ? firstFieldRef : undefined}
                  id={id}
                  type="radio"
                  name={name}
                  className="mt-1 h-4 w-4"
                  checked={value === doc.entity_id && preview.state !== "ok"}
                  onChange={() => {
                    setPasted("");
                    setPreview({ state: "idle" });
                    onChange(doc.entity_id);
                  }}
                />
                <label htmlFor={id} className="min-w-0 break-all text-sm">
                  {doc.title ?? doc.source_uri ?? doc.entity_id}
                  {doc.title && doc.source_uri ? <span className="text-fg-muted"> {doc.source_uri}</span> : null}
                </label>
              </div>
            );
          })
        )}
      </fieldset>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={pasteId} className="text-sm font-medium">
          Or paste an entity ID
        </label>
        <div className="flex gap-2">
          <Input
            ref={shortlist.length === 0 ? firstFieldRef : undefined}
            id={pasteId}
            value={pasted}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => {
              setPasted(event.target.value);
              setPreview({ state: "idle" });
              onChange(null);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                void runPreview();
              }
            }}
          />
          <Button type="button" variant="outline" disabled={!pasted.trim() || preview.state === "loading"} onClick={() => void runPreview()}>
            Preview
          </Button>
        </div>
        <div aria-live="polite" className="text-sm">
          {preview.state === "loading" ? <p className="text-fg-muted">Looking up the document...</p> : null}
          {preview.state === "missing" ? <p className="text-danger-fg">{MISSING_DOCUMENT}</p> : null}
          {preview.state === "error" ? <p className="text-danger-fg">The document could not be loaded. Try again.</p> : null}
          {preview.state === "ok" ? (
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
              <dt className="text-fg-muted">Title</dt>
              <dd className="break-all">{preview.entity.title ?? "Untitled document"}</dd>
              <dt className="text-fg-muted">Source URI</dt>
              <dd className="break-all">{preview.entity.source_uri ?? "Not recorded"}</dd>
              <dt className="text-fg-muted">Classification</dt>
              <dd className="break-all">{preview.entity.classification ?? "Not recorded"}</dd>
            </dl>
          ) : null}
        </div>
      </div>
    </div>
  );
}
