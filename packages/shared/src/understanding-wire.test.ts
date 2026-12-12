// Compile-time wire checks (add-document-understanding): the understanding and
// quality fields are optional, so a pipeline response from before the change
// still type-checks.
import type {
  EntityListItem,
  UnderstandingMeta,
  UnderstandingRatingRequest,
  UnderstandingRatingResponse,
} from "./index.js";

const unrated = {
  entity_id: "e1",
  tenant: "default",
  source: "git",
  source_uri: "git://x/policy.md",
  classification: "internal",
  freshness_state: "fresh",
  updated_at: "2026-12-11T00:00:00Z",
} satisfies EntityListItem;

const rated = { ...unrated, quality_score: 4.2, quality_rating_count: 5 } satisfies EntityListItem;

const meta = {
  model: "gemma4:31b",
  prompt_version: "understanding-v1",
  generated_at: "2026-12-11T00:00:00Z",
  input_truncated: false,
  clipped: true,
} satisfies UnderstandingMeta;

const request = { score: 4, comment: "Misses the escalation step." } satisfies UnderstandingRatingRequest;

const response = {
  quality_score: 4.5,
  quality_rating_count: 2,
  my_rating: { score: 4, comment: null, created_at: "2026-12-11T00:00:00Z" },
} satisfies UnderstandingRatingResponse;

export const understandingWireSamples = [unrated, rated, meta, request, response];
