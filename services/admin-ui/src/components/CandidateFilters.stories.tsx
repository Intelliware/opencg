import type { Meta, StoryObj } from "@storybook/react";
import { CandidateFilters } from "./CandidateFilters";

const facets = {
  types: [
    { value: "depends_on", count: 15 },
    { value: "part_of", count: 4 },
    { value: "related_to", count: 9 },
  ],
  documents: [
    { value: "d-aml", title: "AML Programme Manual", count: 14, grouped: 14 },
    { value: "d-kyc", title: "KYC procedures", count: 10, grouped: 9 },
    { value: "d-untitled", title: null, count: 4, grouped: 4 },
  ],
  extractors: [{ value: "text-extractor/v1/gemma4:31b", count: 28 }],
  confidence_min: 0.41,
  confidence_max: 0.97,
};

export default {
  title: "Graph/CandidateFilters",
  component: CandidateFilters,
  args: { facets, values: { sort: "document" }, onChange: () => {}, clearHref: "/graph?tab=candidates" },
} satisfies Meta<typeof CandidateFilters>;

type Story = StoryObj<typeof CandidateFilters>;

export const Default: Story = {};
export const Filtered: Story = { args: { values: { sort: "confidence", type: "depends_on", document: "d-aml" } } };
export const NoCounts: Story = { args: { facets: undefined } };
export const Phone360: Story = {
  decorators: [(Story) => <div style={{ width: 360 }}><Story /></div>],
};
