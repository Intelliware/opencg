// Candidate relationships for stories and tests: a synthetic AML corpus.
import type { EdgeFacets, EdgeListItem, EvidenceRef, RelationshipType } from "@opencg/shared";

export function evidence(n: number, document: [string, string], extra: Partial<EvidenceRef> = {}): EvidenceRef {
  return {
    entity_id: `chunk-${document[0]}-${n}`,
    title: `${document[1]} (chunk ${n})`,
    document_id: document[0],
    document_title: document[1],
    source_uri: `git://compliance/${document[0]}.md#chunk=${n}`,
    heading_path: "Monitoring > Thresholds",
    span: null,
    ...extra,
  };
}

export const AML_MANUAL: [string, string] = ["d-aml", "AML Programme Manual"];
export const KYC_PROCEDURES: [string, string] = ["d-kyc", "KYC procedures"];
export const OPERATIONS_RUNBOOK: [string, string] = ["d-ops", "Operations runbook"];

export function candidate(id: string, overrides: Partial<EdgeListItem> = {}): EdgeListItem {
  return {
    edge_id: id,
    tenant: "default",
    type: "depends_on",
    from_concept_id: `${id}-from`,
    to_concept_id: `${id}-to`,
    state: "candidate",
    confidence: 0.72,
    extractor_version: "text-extractor/v1/gemma4:31b",
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    evidence_entity_ids: [`chunk-d-aml-1`],
    from_concept_name: "Transaction Monitoring Threshold Tuning",
    from_concept_description: "Adjusting alert thresholds so monitoring catches suspicious activity without flooding analysts.",
    to_concept_name: "AML/ATF Policy",
    to_concept_description: "The bank's anti-money-laundering and anti-terrorist-financing policy.",
    evidence: [
      evidence(1, AML_MANUAL, {
        span: "Threshold changes must follow the AML/ATF Policy and be approved by the Chief Anti-Money Laundering Officer.",
      }),
    ],
    ...overrides,
  };
}

export const VOCABULARY: RelationshipType[] = [
  { name: "depends_on", description: "A requires B to function (semantic dependency, not necessarily a code call)", directed: true },
  { name: "part_of", description: "A is a component of B", directed: true },
  { name: "related_to", description: "A and B are connected in a way no other type names", directed: false },
];

export const FACETS: EdgeFacets = {
  types: [
    { value: "depends_on", count: 2 },
    { value: "part_of", count: 1 },
  ],
  documents: [
    { value: "d-aml", title: "AML Programme Manual", count: 2, grouped: 2 },
    { value: "d-kyc", title: "KYC procedures", count: 1, grouped: 1 },
    { value: "d-ops", title: "Operations runbook", count: 1, grouped: 0 },
  ],
  extractors: [{ value: "text-extractor/v1/gemma4:31b", count: 3 }],
  confidence_min: 0.41,
  confidence_max: 0.91,
};

export const CANDIDATES: EdgeListItem[] = [
  candidate("e1", { confidence: 0.91 }),
  candidate("e2", {
    type: "part_of",
    confidence: 0.41,
    from_concept_name: "Customer Risk Rating",
    from_concept_description: null,
    to_concept_name: "KYC Programme",
    to_concept_description: "Know-your-customer controls for onboarding and periodic review.",
    evidence: [evidence(3, AML_MANUAL, { heading_path: null })],
  }),
  candidate("e3", {
    from_concept_name: "Beneficial Ownership Check",
    to_concept_name: "Corporate Onboarding",
    evidence: [evidence(4, OPERATIONS_RUNBOOK), evidence(2, KYC_PROCEDURES, { span: "Identify every person owning 25% or more." })],
  }),
];
