import type { Meta, StoryObj } from "@storybook/react";
import { useEffect, useState } from "react";

/**
 * The living reference for the design tokens. Nothing here hard-codes a
 * value: the swatches take their colour from the token through a Tailwind
 * class, and the captions read the same variable back out of the document, so
 * flipping the theme toolbar re-renders both.
 */

/** The resolved value of a CSS variable, re-read whenever the theme changes. */
function useTokenValues(names: readonly string[]): Record<string, string> {
  const [values, setValues] = useState<Record<string, string>>({});
  useEffect(() => {
    const read = () => {
      const styles = getComputedStyle(document.documentElement);
      setValues(Object.fromEntries(names.map((n) => [n, styles.getPropertyValue(`--${n}`).trim()])));
    };
    read();
    const observer = new MutationObserver(read);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, [names]);
  return values;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mb-8">
      <h2 className="mb-3 text-base font-semibold text-foreground">{title}</h2>
      {children}
    </section>
  );
}

function Caption({ name, value }: { name: string; value?: string }) {
  return (
    <div className="mt-1 min-w-0">
      <div className="truncate font-mono text-xs text-foreground">--{name}</div>
      <div className="truncate font-mono text-xs text-muted-foreground">{value || "—"}</div>
    </div>
  );
}

const COLOURS: ReadonlyArray<{ group: string; swatches: ReadonlyArray<[string, string]> }> = [
  {
    group: "Surfaces",
    swatches: [
      ["bg", "bg-surface"],
      ["bg-subtle", "bg-surface-subtle"],
      ["panel", "bg-surface-panel"],
      ["elevated", "bg-surface-elevated"],
      ["overlay", "bg-surface-overlay"],
    ],
  },
  {
    group: "Text",
    swatches: [
      ["fg", "bg-fg"],
      ["fg-muted", "bg-fg-muted"],
      ["fg-subtle", "bg-fg-subtle"],
      ["fg-dimmed", "bg-fg-dimmed"],
      ["fg-on-brand", "bg-fg-on-brand"],
    ],
  },
  {
    group: "Lines and focus",
    swatches: [
      ["border", "bg-border"],
      ["border-strong", "bg-border-strong"],
      ["ring", "bg-ring"],
    ],
  },
  {
    group: "Brand",
    swatches: [
      ["brand", "bg-brand"],
      ["brand-hover", "bg-brand-hover"],
      ["brand-subtle", "bg-brand-subtle"],
    ],
  },
  {
    group: "Status",
    swatches: [
      ["success", "bg-success"],
      ["success-fg", "bg-success-fg"],
      ["success-subtle", "bg-success-subtle"],
      ["warning", "bg-warning"],
      ["warning-fg", "bg-warning-fg"],
      ["warning-subtle", "bg-warning-subtle"],
      ["danger", "bg-danger"],
      ["danger-fg", "bg-danger-fg"],
      ["danger-subtle", "bg-danger-subtle"],
      ["info", "bg-info"],
      ["info-fg", "bg-info-fg"],
      ["info-subtle", "bg-info-subtle"],
    ],
  },
  {
    group: "Charts",
    swatches: [
      ["chart-1", "bg-chart-1"],
      ["chart-2", "bg-chart-2"],
      ["chart-3", "bg-chart-3"],
      ["chart-4", "bg-chart-4"],
      ["chart-5", "bg-chart-5"],
    ],
  },
];

const TYPE: ReadonlyArray<[string, string]> = [
  ["text-xs", "text-[length:var(--text-xs)]"],
  ["text-sm", "text-[length:var(--text-sm)]"],
  ["text-base", "text-[length:var(--text-base)]"],
  ["text-md", "text-[length:var(--text-md)]"],
  ["text-lg", "text-[length:var(--text-lg)]"],
  ["text-xl", "text-[length:var(--text-xl)]"],
];

const SPACE: ReadonlyArray<[string, string]> = [
  ["space-1", "w-1"],
  ["space-2", "w-2"],
  ["space-3", "w-3"],
  ["space-4", "w-4"],
  ["space-5", "w-5"],
  ["space-6", "w-6"],
  ["space-7", "w-7"],
  ["space-8", "w-8"],
];

const RADIUS: ReadonlyArray<[string, string]> = [
  ["radius-sm", "rounded-sm"],
  ["radius", "rounded-md"],
  ["radius-lg", "rounded-lg"],
];

const SHADOW: ReadonlyArray<[string, string]> = [
  ["shadow-1", "shadow-1"],
  ["shadow-2", "shadow-2"],
  ["shadow-3", "shadow-3"],
];

const MOTION = ["duration-fast", "duration-base", "ease-out"] as const;

const ALL_NAMES = [
  ...COLOURS.flatMap((g) => g.swatches.map(([name]) => name)),
  ...TYPE.map(([name]) => name),
  ...SPACE.map(([name]) => name),
  ...RADIUS.map(([name]) => name),
  ...SHADOW.map(([name]) => name),
  ...MOTION,
];

function Foundations() {
  const values = useTokenValues(ALL_NAMES);
  return (
    <div className="max-w-4xl">
      {COLOURS.map(({ group, swatches }) => (
        <Section key={group} title={group}>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {swatches.map(([name, className]) => (
              <div key={name} className="min-w-0">
                <div className={`h-12 w-full rounded-md border ${className}`} />
                <Caption name={name} value={values[name]} />
              </div>
            ))}
          </div>
        </Section>
      ))}

      <Section title="Type scale">
        <div className="space-y-2">
          {TYPE.map(([name, className]) => (
            <div key={name} className="flex items-baseline gap-4">
              <span className={`${className} text-foreground`}>The quick brown fox</span>
              <span className="font-mono text-xs text-muted-foreground">
                --{name} · {values[name] || "—"}
              </span>
            </div>
          ))}
        </div>
      </Section>

      <Section title="Spacing">
        <div className="space-y-1.5">
          {SPACE.map(([name, className]) => (
            <div key={name} className="flex items-center gap-4">
              <span className={`${className} h-3 rounded-sm bg-brand`} />
              <span className="font-mono text-xs text-muted-foreground">
                --{name} · {values[name] || "—"}
              </span>
            </div>
          ))}
        </div>
      </Section>

      <Section title="Radius">
        <div className="flex flex-wrap gap-4">
          {RADIUS.map(([name, className]) => (
            <div key={name} className="min-w-0">
              <div className={`h-12 w-24 border bg-surface-subtle ${className}`} />
              <Caption name={name} value={values[name]} />
            </div>
          ))}
        </div>
      </Section>

      <Section title="Elevation">
        <div className="flex flex-wrap gap-6 p-2">
          {SHADOW.map(([name, className]) => (
            <div key={name} className="min-w-0">
              <div className={`h-12 w-24 rounded-md bg-card ${className}`} />
              <Caption name={name} value={values[name]} />
            </div>
          ))}
        </div>
      </Section>

      <Section title="Motion">
        <div className="space-y-2">
          {MOTION.map((name) => (
            <div key={name} className="flex items-center gap-4">
              <span className="font-mono text-xs text-foreground">--{name}</span>
              <span className="font-mono text-xs text-muted-foreground">{values[name] || "—"}</span>
            </div>
          ))}
          <p className="text-xs text-muted-foreground">
            Both durations resolve to 0ms under prefers-reduced-motion.
          </p>
        </div>
      </Section>
    </div>
  );
}

const meta: Meta<typeof Foundations> = {
  title: "Foundations/Tokens",
  component: Foundations,
};
export default meta;

export const Tokens: StoryObj<typeof Foundations> = {};
