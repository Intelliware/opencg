import type { Meta, StoryObj } from "@storybook/react";
import { EntityDetail } from "./EntityDetail";

const meta: Meta<typeof EntityDetail> = {
  title: "Admin/EntityDetail",
  component: EntityDetail,
};
export default meta;

type Story = StoryObj<typeof EntityDetail>;

const base = {
  entity: {
    entity_id: "1e8f2173-e739-59ae-a873-f754d7f1bc3c",
    tenant: "default",
    source: "git",
    source_uri: "git://anthropic-cookbook/misc/prompt_caching.ipynb",
    title: "misc/prompt_caching.ipynb",
    classification: "internal",
    freshness_state: "fresh",
    updated_at: new Date("2026-06-11T12:00:00Z").toISOString(),
    tombstoned_at: null,
    body: "# Prompt caching\n\nThis notebook walks through how prompt caching works...",
    content_hash: "abc123def456",
    metadata: { path: "misc/prompt_caching.ipynb", ext: ".ipynb", size: 4123 },
    source_revision: "abc",
    parent_entity_id: null,
    created_at: new Date("2026-06-11T12:00:00Z").toISOString(),
    ingested_at: new Date("2026-06-11T12:00:00Z").toISOString(),
    last_verified_at: new Date("2026-06-11T12:00:00Z").toISOString(),
    lineage: {
      parent: null,
      children: [
        { entity_id: "c1", title: "chunk 0", source_uri: "git://x#chunk=0" },
        { entity_id: "c2", title: "chunk 1", source_uri: "git://x#chunk=1" },
      ],
    },
    audit_appearances: [],
  },
  onTombstone: () => alert("tombstone"),
};

export const Default: Story = { args: base };

const summary =
  "How employees report suspected wrongdoing in confidence, and how reports are investigated.";

export const WithDescription: Story = {
  args: {
    ...base,
    entity: {
      ...base.entity,
      title: "Whistleblower Policy",
      description: summary,
      doc_type: "policy",
      owner: "Chief Human Resources Officer",
      metadata: {
        ...base.entity.metadata,
        description_source: "front_matter",
        description_derived: summary,
        front_matter: { doc_type: "policy", version: "2.0" },
      },
      lineage: {
        parent: null,
        children: [
          {
            entity_id: "c1",
            title: "Whistleblower Policy (chunk 0)",
            source_uri: "git://x#chunk=0",
            description: "Anyone who works for the bank may raise a concern, by name or anonymously.",
          },
          { entity_id: "c2", title: "Whistleblower Policy (chunk 1)", source_uri: "git://x#chunk=1" },
        ],
      },
    },
  },
};

export const WithDescriptionForAdmin: Story = {
  args: {
    ...WithDescription.args,
    canEditDescription: true,
    onSaveDescription: async () => undefined,
  },
};

const understanding =
  "A whistleblowing policy that tells all employees how to report suspected wrongdoing in " +
  "confidence, who receives reports and how fast they are escalated to the Audit Committee. " +
  "It relies on the Code of Conduct and the Fraud Policy.";

export const WithUnderstanding: Story = {
  args: {
    ...WithDescription.args,
    entity: {
      ...WithDescription.args!.entity!,
      understanding,
      understanding_meta: {
        model: "gemma4:31b",
        prompt_version: "understanding-v1",
        generated_at: "2026-12-11T09:00:00Z",
        input_truncated: false,
        clipped: false,
      },
      quality_score: 4.2,
      quality_rating_count: 5,
      my_rating: { score: 4, comment: null, created_at: "2026-12-11T10:00:00Z" },
    },
    onRateUnderstanding: async (score: number) => ({
      quality_score: 4.2,
      quality_rating_count: 5,
      my_rating: { score, comment: null, created_at: new Date().toISOString() },
    }),
  },
};

export const ChunkHasNoUnderstanding: Story = {
  args: {
    ...base,
    entity: {
      ...base.entity,
      title: "Whistleblower Policy (chunk 0)",
      parent_entity_id: "p0",
      lineage: {
        parent: { entity_id: "p0", title: "Whistleblower Policy", source_uri: "git://x" },
        children: [],
      },
    },
  },
};

export const WithoutDescription: Story = {
  args: { ...base, entity: { ...base.entity, description: null } },
};

export const Empty: Story = {
  args: {
    entity: {
      ...base.entity,
      body: "",
      lineage: { parent: null, children: [] },
      metadata: {},
    },
  },
};

export const Tombstoned: Story = {
  args: {
    entity: {
      ...base.entity,
      tombstoned_at: new Date("2026-06-11T13:00:00Z").toISOString(),
    },
  },
};

export const Error: Story = {
  args: {
    entity: {
      ...base.entity,
      tombstoned_at: new Date("2026-06-11T13:00:00Z").toISOString(),
      audit_appearances: [
        {
          id: 42,
          created_at: new Date("2026-06-11T12:30:00Z").toISOString(),
          correlation_id: "failed-retrieval",
          tool: "retrieve_for_context",
          query: "failed request",
          outcome: "error",
        },
      ],
    },
  },
};
