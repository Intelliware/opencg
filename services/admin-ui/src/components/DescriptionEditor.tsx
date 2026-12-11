"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

export const DESCRIPTION_MAX_CHARS = 300;

export interface DescriptionEditorProps {
  /** The entity's description; null when its text yields none. */
  description?: string | null;
  /** `metadata.description_derived`: the document's own text, from the rule. */
  derived?: string | null;
  /** `metadata.description_source`: front_matter, first_paragraph, docstring, comment or edited. */
  source?: string | null;
  editedBy?: string | null;
  editedAt?: string | null;
  /** Admins get Edit and Reset; readers see the text only. */
  canEdit?: boolean;
  /**
   * Save new text, or reset with `null`. Resolve to an error message to show,
   * or to nothing on success.
   */
  onSave?: (text: string | null) => Promise<string | null | void>;
  /** Start in the editing state (stories). */
  initialEditing?: boolean;
  /** Start with an error shown (stories). */
  initialError?: string | null;
}

const SOURCE_LABELS: Record<string, string> = {
  front_matter: "from the document's summary",
  first_paragraph: "from the document's first paragraph",
  docstring: "from the docstring",
  comment: "from the leading comment",
};

/** One line: the editor never lets a newline in (the pipeline would refuse it). */
function oneLine(text: string): string {
  return text.replace(/[\r\n]+/g, " ");
}

export function DescriptionEditor({
  description,
  derived,
  source,
  editedBy,
  editedAt,
  canEdit = false,
  onSave,
  initialEditing = false,
  initialError = null,
}: DescriptionEditorProps) {
  const [editing, setEditing] = useState(initialEditing);
  const [draft, setDraft] = useState(description ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(initialError);

  const edited = source === "edited";
  const trimmed = draft.trim();
  const tooLong = trimmed.length > DESCRIPTION_MAX_CHARS;
  const editable = canEdit && onSave != null;

  const save = async (text: string | null) => {
    if (!onSave) return;
    setBusy(true);
    setError(null);
    try {
      const problem = await onSave(text);
      if (problem) {
        setError(problem);
        return;
      }
      setEditing(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-1.5" data-testid="description-editor">
      {editing ? (
        <>
          <label htmlFor="entity-description" className="sr-only">
            Description
          </label>
          <textarea
            id="entity-description"
            className="min-h-[72px] w-full rounded-md border bg-background p-2 text-sm"
            value={draft}
            rows={3}
            onChange={(e) => setDraft(oneLine(e.target.value))}
            aria-invalid={tooLong || undefined}
          />
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={cn(
                "text-xs",
                tooLong ? "text-red-600 dark:text-red-400" : "text-muted-foreground",
              )}
            >
              {trimmed.length} / {DESCRIPTION_MAX_CHARS}
            </span>
            <Button
              type="button"
              size="sm"
              disabled={busy || trimmed.length === 0 || tooLong}
              onClick={() => save(trimmed)}
            >
              Save
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => {
                setEditing(false);
                setError(null);
                setDraft(description ?? "");
              }}
            >
              Cancel
            </Button>
          </div>
        </>
      ) : (
        <div className="flex flex-wrap items-baseline gap-2">
          {description ? (
            <p className="m-0 text-sm">{description}</p>
          ) : (
            <p className="m-0 text-sm text-muted-foreground">No description.</p>
          )}
          {editable ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => {
                setDraft(description ?? "");
                setError(null);
                setEditing(true);
              }}
            >
              Edit
            </Button>
          ) : null}
        </div>
      )}

      {edited ? (
        <p className="m-0 text-xs text-muted-foreground" suppressHydrationWarning>
          Edited{editedBy ? ` by ${editedBy}` : ""}
          {editedAt ? ` on ${new Date(editedAt).toLocaleDateString()}` : ""}
        </p>
      ) : source && SOURCE_LABELS[source] ? (
        <p className="m-0 text-xs text-muted-foreground">{SOURCE_LABELS[source]}</p>
      ) : null}

      {edited && derived !== description ? (
        <div className="rounded-md border border-dashed p-2">
          <div className="text-xs text-muted-foreground">Document&apos;s own text</div>
          <p className="m-0 text-sm text-muted-foreground">{derived || "None."}</p>
        </div>
      ) : null}

      {edited && editable && !editing ? (
        <div>
          <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => save(null)}>
            Reset to the document&apos;s own text
          </Button>
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="rounded-md border border-destructive/50 p-2 text-sm text-red-600 dark:text-red-400"
        >
          {error}
        </div>
      ) : null}
    </div>
  );
}
