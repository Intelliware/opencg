"use client";

import { useId, useState } from "react";
import { Star } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

export const RATING_COMMENT_MAX_CHARS = 500;

/** The five scores and their accessible labels, 1 (wrong) to 5 (exact). */
export const RATING_LABELS = [
  "1, wrong",
  "2, mostly wrong",
  "3, partly right",
  "4, mostly right",
  "5, exact",
] as const;

export interface RatingControlProps {
  /** The caller's current score on this understanding, if they rated it. */
  myScore?: number | null;
  myComment?: string | null;
  /**
   * Save a score and optional comment. Resolve to an error message to show, or
   * to nothing on success.
   */
  onSave?: (score: number, comment: string | null) => Promise<string | null | void>;
  /** Start with a score picked (stories). */
  initialScore?: number | null;
  /** Start with an error shown (stories). */
  initialError?: string | null;
}

/**
 * Five radio buttons drawn as stars inside a fieldset, so arrow keys move the
 * score and Enter submits it. The comment and Save appear once a score is
 * picked, or show the caller's earlier comment.
 */
export function RatingControl({
  myScore = null,
  myComment = null,
  onSave,
  initialScore = null,
  initialError = null,
}: RatingControlProps) {
  const name = useId();
  const [score, setScore] = useState<number | null>(initialScore ?? myScore);
  const [comment, setComment] = useState(myComment ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(initialError);
  const [saved, setSaved] = useState({ score: myScore, comment: (myComment ?? "").trim() });

  const trimmed = comment.trim();
  const tooLong = trimmed.length > RATING_COMMENT_MAX_CHARS;
  const changed = score !== saved.score || trimmed !== saved.comment;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!onSave || score == null || tooLong || busy) return;
    setBusy(true);
    setError(null);
    try {
      const problem = await onSave(score, trimmed || null);
      if (problem) {
        setError(problem);
        return;
      }
      setSaved({ score, comment: trimmed });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="flex flex-col gap-2" onSubmit={submit} data-testid="rating-control">
      <fieldset className="m-0 min-w-0 border-0 p-0" disabled={!onSave || busy}>
        <legend className="mb-1 p-0 text-sm font-medium">
          How well does this capture the document?
        </legend>
        <div className="flex items-center gap-0.5">
          {RATING_LABELS.map((label, i) => {
            const value = i + 1;
            const id = `${name}-${value}`;
            const filled = score != null && value <= score;
            return (
              <span key={value} className="relative">
                <input
                  id={id}
                  type="radio"
                  name={name}
                  value={value}
                  checked={score === value}
                  onChange={() => setScore(value)}
                  className="peer sr-only"
                />
                <label
                  htmlFor={id}
                  title={label}
                  className="flex cursor-pointer rounded p-0.5 peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-disabled:cursor-default"
                >
                  <Star
                    aria-hidden="true"
                    className={cn(
                      "h-5 w-5",
                      filled
                        ? "fill-amber-400 text-amber-500 dark:fill-amber-300 dark:text-amber-300"
                        : "text-muted-foreground",
                    )}
                  />
                  <span className="sr-only">{label}</span>
                </label>
              </span>
            );
          })}
          {score != null ? (
            <span className="ml-2 text-xs text-muted-foreground">
              {RATING_LABELS[score - 1]}
            </span>
          ) : null}
        </div>
      </fieldset>

      {saved.score != null && !changed ? (
        <p className="m-0 text-xs text-muted-foreground" data-testid="my-rating">
          Your rating: {saved.score} of 5
        </p>
      ) : null}

      {score != null && onSave ? (
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${name}-comment`} className="text-xs text-muted-foreground">
            Comment (optional)
          </label>
          <textarea
            id={`${name}-comment`}
            className="min-h-[56px] w-full rounded-md border bg-background p-2 text-sm"
            rows={2}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            aria-invalid={tooLong || undefined}
            disabled={busy}
          />
          <div className="flex items-center gap-2">
            <span
              className={cn(
                "text-xs",
                tooLong ? "text-red-600 dark:text-red-400" : "text-muted-foreground",
              )}
            >
              {trimmed.length} / {RATING_COMMENT_MAX_CHARS}
            </span>
            <Button type="submit" size="sm" disabled={busy || tooLong || !changed}>
              Save
            </Button>
          </div>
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
    </form>
  );
}
