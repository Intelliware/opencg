import type { Meta, StoryObj } from "@storybook/react";
import type { VectorSearchHit } from "@opencg/shared";
import { Card } from "@/components/ui/card";
import { VectorResultGroup, groupHitsByDocument } from "./VectorResultGroup";

const meta: Meta<typeof VectorResultGroup> = {
  title: "Admin/VectorResultGroup",
  component: VectorResultGroup,
  decorators: [
    (Story) => (
      <Card className="overflow-hidden">
        <Story />
      </Card>
    ),
  ],
};
export default meta;

type Story = StoryObj<typeof VectorResultGroup>;

const DOC = "5b0c62f4-2a8e-5d4f-9a51-0e7f3c1d2b6a";

function passage(chunk: number, score: number, snippet: string): VectorSearchHit {
  return {
    entity_id: `${DOC}-chunk-${chunk}`,
    score,
    source: "git",
    source_uri: "git://handbook/payments/fee-schedule.md",
    title: "Fee schedule for card accounts",
    classification: "internal",
    snippet,
    collection: "default__git",
    parent_entity_id: DOC,
    chunk_index: chunk,
  };
}

const best = passage(
  3,
  0.8412,
  "Annual fees are waived in the first year for every card account opened through the branch network, and in later years when spending passes the threshold.",
);

export const OnePassage: Story = {
  args: { group: groupHitsByDocument([best])[0], topK: 10 },
};

export const SeveralPassages: Story = {
  args: {
    group: {
      documentId: DOC,
      hits: [
        { hit: best, rank: 1 },
        { hit: passage(7, 0.7311, "Foreign transaction fees are 2.5% of the converted amount."), rank: 4 },
        { hit: passage(0, 0.6904, "This page lists every fee a card account can incur."), rank: 9 },
      ],
    },
    topK: 10,
  },
};

export const WholeDocument: Story = {
  args: {
    group: groupHitsByDocument([
      { ...best, entity_id: DOC, parent_entity_id: null, chunk_index: null, collection: undefined },
    ])[0],
    topK: 10,
  },
};

export const Phone: Story = {
  args: SeveralPassages.args,
  parameters: { viewport: { defaultViewport: "mobile1" } },
  globals: { viewport: { value: "mobile1" } },
};
