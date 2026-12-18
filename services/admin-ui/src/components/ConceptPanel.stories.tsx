import type { Meta, StoryObj } from "@storybook/react";
import type { ConceptDetail, ConceptKind, Entity } from "@opencg/shared";
import { ConceptPanelView, type ConceptPanelViewProps } from "./ConceptPanel";

const T = "2026-12-12T21:04:14Z";

const neighbour = (id: string, name: string, type: string, outgoing: boolean, span?: string) => ({
  edge: {
    edge_id: `e-${id}`,
    tenant: "default",
    type,
    from_concept_id: outgoing ? "wire-review" : id,
    to_concept_id: outgoing ? id : "wire-review",
    state: "confirmed" as const,
    confidence: 0.92,
    created_at: T,
    updated_at: T,
  },
  peer: { concept_id: id, tenant: "default", name, state: "confirmed" as const, aliases: [], updated_at: T },
  evidence_entity_ids: ["chunk-1"],
  evidence: [
    {
      entity_id: "chunk-1",
      title: "Wire Fraud Review Procedure (chunk 1)",
      document_id: "doc-1",
      document_title: "Wire Fraud Review Procedure",
      heading_path: "Wire fraud review > Thresholds",
      span: span ?? null,
    },
  ],
});

const concept: ConceptDetail = {
  concept_id: "wire-review",
  tenant: "default",
  name: "Manual fraud review",
  dedupe_key: "manual fraud review",
  state: "confirmed",
  aliases: ["wire review", "fraud hold"],
  description: "A two-person check of an outgoing wire before it is released.",
  extractor_version: "text-extractor/v2/gemma4:31b",
  created_at: T,
  updated_at: T,
  sources: [
    { entity_id: "chunk-1", title: "Wire Fraud Review Procedure (chunk 1)", document_id: "doc-1", document_title: "Wire Fraud Review Procedure" },
    { entity_id: "chunk-7", title: "Payments Incident Runbook (chunk 3)", document_id: "doc-2", document_title: "Payments Incident Runbook" },
  ],
  neighbours_confirmed: [
    neighbour("ops", "Fraud operations team", "implemented_by", true, "Reviews are performed by two approvers from fraud operations."),
    neighbour("wire", "Outgoing wire", "uses", false, "Outgoing wires of CAD 50,000 or more go to manual fraud review."),
  ],
  neighbours_candidate: [neighbour("hr", "High-risk country list", "depends_on", true)],
};

const documents: Entity[] = [
  {
    entity_id: "doc-1",
    title: "Wire Fraud Review Procedure",
    source: "git",
    source_uri: "git://opencg-demo-payments-confidential/wire-fraud-review.md",
    classification: "confidential:payments",
    freshness_state: "fresh",
    updated_at: T,
    description: "When an outgoing wire needs manual review, who approves it, and how fast.",
    quality_score: 4.2,
    quality_rating_count: 5,
    body: "",
    content_hash: "h",
    metadata: { description_source: "first_paragraph" },
    created_at: T,
    ingested_at: T,
    last_verified_at: T,
    lineage: { parent: null, children: [] },
    audit_appearances: [],
    understanding:
      "Sets the CAD 50,000 threshold for manual review of outgoing wires, CAD 10,000 for high-risk countries, and requires two approvers.",
    understanding_meta: { model: "gemma4:31b", provider: "ollama-cloud", generated_at: T, prompt_version: "understanding/v1" },
  } as unknown as Entity,
  {
    entity_id: "doc-2",
    title: "Payments Incident Runbook",
    source: "git",
    source_uri: "git://opencg-demo-payments-internal/incident-runbook.md",
    classification: "internal",
    freshness_state: "fresh",
    updated_at: T,
    description: "Who decides what during a payments incident.",
    body: "",
    content_hash: "h",
    metadata: {},
    created_at: T,
    ingested_at: T,
    last_verified_at: T,
    lineage: { parent: null, children: [] },
    audit_appearances: [],
  } as unknown as Entity,
];

const noop = () => {};

export default {
  title: "Graph/ConceptPanel",
  component: ConceptPanelView,
  parameters: { layout: "fullscreen" },
  args: {
    open: true,
    onClose: noop,
    load: { status: "ready", concept },
    documents: { status: "ready", documents, more: 0 },
    canWrite: true,
    canGoBack: false,
    onBack: noop,
    onNavigate: noop,
    onRetry: noop,
    onChanged: noop,
    onTombstoned: noop,
    onOpenInMap: noop,
  } satisfies ConceptPanelViewProps,
} satisfies Meta<typeof ConceptPanelView>;

type Story = StoryObj<typeof ConceptPanelView>;

export const Full: Story = {};
export const Loading: Story = { args: { load: { status: "loading" }, documents: { status: "loading" } } };
export const CandidateConcept: Story = {
  args: { load: { status: "ready", concept: { ...concept, state: "candidate", description: null } }, canGoBack: true },
};
export const NoRelationships: Story = {
  args: { load: { status: "ready", concept: { ...concept, neighbours_confirmed: [], neighbours_candidate: [] } } },
};
export const InCommunity: Story = {
  args: {
    load: { status: "ready", concept: { ...concept, community: { id: "k1", label: "Payments controls", size: 12 } } },
    communitySummary: "Controls that review and release outgoing payments.",
    onShowCommunity: () => {},
  },
};
export const NotInCommunity: Story = {
  args: { load: { status: "ready", concept: { ...concept, community: null } } },
};
export const Reader: Story = { args: { canWrite: false } };
export const Unavailable: Story = { args: { load: { status: "missing" } } };
export const PolicyOutage: Story = { args: { load: { status: "policy" } } };
export const LoadError: Story = { args: { load: { status: "error" } } };
export const Editing: Story = { args: { initialEditing: true } };
export const Phone: Story = {
  parameters: { viewport: { defaultViewport: "mobile1" } },
  globals: { viewport: { value: "mobile1" } },
};

const kind = (id: string, name: string, parent: string | null = null): ConceptKind => ({
  kind_id: id,
  tenant: "default",
  name,
  aliases: [],
  parent_kind_id: parent,
  origin: "induced",
  state: "confirmed",
  created_at: T,
  updated_at: T,
});
const kinds = [kind("product", "Product"), kind("rail", "Payment rail", "product")];

/** On the ontology screens: the kind and its trail. */
export const WithKind: Story = {
  args: { load: { status: "ready", concept: { ...concept, kind_id: "rail" } }, kinds },
};
/** Unkinded, or the kind is hidden from this caller: the same "No kind". */
export const NoKind: Story = { args: { kinds } };
