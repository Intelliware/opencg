import type { Meta, StoryObj } from "@storybook/react";
import { BarChart } from "@tremor/react";
import { BreakdownCard } from "./BreakdownCard";

const meta: Meta<typeof BreakdownCard> = {
  title: "Admin/BreakdownCard",
  component: BreakdownCard,
  decorators: [(Story) => <div className="max-w-xl"><Story /></div>],
};
export default meta;

type Story = StoryObj<typeof BreakdownCard>;

const data = [
  { day: "Mon", queries: 32, errors: 2 },
  { day: "Tue", queries: 51, errors: 0 },
  { day: "Wed", queries: 18, errors: 4 },
  { day: "Thu", queries: 64, errors: 1 },
  { day: "Fri", queries: 47, errors: 0 },
];

/** One series: no legend. */
export const Default: Story = {
  args: {
    title: "Query activity",
    href: "/queries",
    description: "Audited queries per UTC day, last 5 days",
    summary: "193 queries in the last 5 days; the busiest day was 4 December with 64.",
    children: <BarChart data={data} index="day" categories={["queries"]} colors={["chart-1"]} className="h-48" showLegend />,
  },
};

/** Two series: the card's own legend, with token swatches. Tremor's is turned off. */
export const TwoSeries: Story = {
  args: {
    ...Default.args,
    series: [
      { name: "queries", color: "chart-1" },
      { name: "errors", color: "chart-3" },
    ],
    children: (
      <BarChart
        data={data}
        index="day"
        categories={["queries", "errors"]}
        colors={["chart-1", "chart-3"]}
        className="h-48"
        showLegend
      />
    ),
  },
};

export const Loading: Story = { args: { ...Default.args, loading: true } };

export const ErrorState: Story = { args: { ...Default.args, error: "The pipeline answered with an error." } };
