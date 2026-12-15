"use client";

import { useState } from "react";
import type {
  UnderstandingMeta,
  UnderstandingRating,
  UnderstandingRatingResponse,
} from "@opencg/shared";
import { RatingControl } from "@/components/RatingControl";
import { qualityText } from "@/components/QualityBadge";

const FAILURE_TEXT: Record<string, string> = {
  timeout: "the model did not reply in time",
  provider: "the model provider returned an error",
  parse: "the model's reply could not be used",
};

export interface UnderstandingCardProps {
  understanding?: string | null;
  meta?: UnderstandingMeta | null;
  qualityScore?: number | null;
  ratingCount?: number | null;
  myRating?: UnderstandingRating | null;
  /**
   * Save a rating. Resolve to the pipeline's response, or to an error message to
   * show. Without it the control is read-only.
   */
  onRate?: (
    score: number,
    comment: string | null,
  ) => Promise<UnderstandingRatingResponse | string>;
  /** Start with an error shown in the rating control (stories). */
  initialError?: string | null;
}

/** "11 Dec 2026", the same on the server and in the browser. */
function day(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/**
 * A document's understanding: a model's reading in at most 100 words, who wrote
 * it and when, its quality score, and the caller's rating control. The score
 * updates in place after a rating is saved.
 */
export function UnderstandingCard({
  understanding,
  meta,
  qualityScore = null,
  ratingCount = 0,
  myRating = null,
  onRate,
  initialError = null,
}: UnderstandingCardProps) {
  const [quality, setQuality] = useState({ score: qualityScore, count: ratingCount ?? 0 });
  const [mine, setMine] = useState<UnderstandingRating | null>(myRating);

  if (!understanding) {
    const failed = meta?.last_error ? FAILURE_TEXT[meta.last_error] ?? meta.last_error : null;
    return (
      <div className="flex flex-col gap-1" data-testid="understanding-card">
        <p className="m-0 text-sm text-muted-foreground">No understanding yet.</p>
        {failed ? (
          <p className="m-0 text-xs text-muted-foreground">The last attempt failed: {failed}.</p>
        ) : null}
      </div>
    );
  }

  const save = async (score: number, comment: string | null) => {
    if (!onRate) return null;
    const out = await onRate(score, comment);
    if (typeof out === "string") return out;
    setQuality({ score: out.quality_score, count: out.quality_rating_count });
    setMine(out.my_rating);
    return null;
  };

  return (
    <div className="flex flex-col gap-3" data-testid="understanding-card">
      <div className="flex flex-col gap-1">
        <p className="m-0 text-sm">{understanding}</p>
        {meta?.model ? (
          <p className="m-0 text-xs text-muted-foreground" suppressHydrationWarning>
            Written by {meta.model}
            {meta.generated_at ? ` on ${day(meta.generated_at)}` : ""}
            {meta.input_truncated ? ", from the first part of the document" : ""}
          </p>
        ) : null}
      </div>
      <div className="flex flex-col gap-0.5">
        <div className="text-xs text-muted-foreground">
          Quality (from ratings of its understanding)
        </div>
        <div className="text-sm font-medium" data-testid="quality-score" aria-live="polite">
          {qualityText(quality.score, quality.count)}
        </div>
      </div>
      <RatingControl
        key={mine?.created_at ?? "unrated"}
        myScore={mine?.score ?? null}
        myComment={mine?.comment ?? null}
        onSave={onRate ? save : undefined}
        initialError={initialError}
      />
    </div>
  );
}
