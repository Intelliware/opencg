// Runs axe with the gates' rules and splits the findings the gates fail on from
// the ones they only report. Shared by a11y.spec.ts and stories-a11y.spec.ts.
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { WCAG_TAGS } from "./a11y-exceptions";

const BLOCKING = new Set(["serious", "critical"]);

export interface Finding {
  rule: string;
  impact: string;
  /** axe's selector for the element. */
  target: string;
  html: string;
}

export interface Listed {
  rule: string;
  target: string;
}

export interface Check<E extends Listed> {
  /** `serious` and `critical` findings that no entry covers: these fail the gate. */
  unlisted: Finding[];
  /** The entries that covered at least one finding. */
  used: Set<E>;
  /** `moderate` and `minor` findings, reported but not failed on. */
  reported: Finding[];
}

export async function axeFindings(page: Page): Promise<Finding[]> {
  const result = await new AxeBuilder({ page }).withTags([...WCAG_TAGS]).analyze();
  return result.violations.flatMap((violation) =>
    violation.nodes.map((node) => ({
      rule: violation.id,
      impact: node.impact ?? violation.impact ?? "unknown",
      target: node.target.map(String).join(" "),
      html: node.html.replace(/\s+/g, " ").slice(0, 160),
    })),
  );
}

/** Whether an entry covers a finding: the same rule, on an element its selector matches. */
async function covers(page: Page, entry: Listed, finding: Finding): Promise<boolean> {
  if (entry.rule !== finding.rule) return false;
  return page.evaluate(
    ([target, selector]) => document.querySelector(target)?.matches(selector) ?? false,
    [finding.target, entry.target] as const,
  );
}

/** Runs axe on the page as it is, and sorts its findings against the entries. */
export async function checkPage<E extends Listed>(page: Page, entries: readonly E[]): Promise<Check<E>> {
  const check: Check<E> = { unlisted: [], used: new Set(), reported: [] };
  for (const finding of await axeFindings(page)) {
    if (!BLOCKING.has(finding.impact)) {
      check.reported.push(finding);
      continue;
    }
    let listed = false;
    for (const entry of entries) {
      if (await covers(page, entry, finding)) {
        check.used.add(entry);
        listed = true;
      }
    }
    if (!listed) check.unlisted.push(finding);
  }
  return check;
}

export function describeFinding(where: string, finding: Finding): string {
  return `${finding.rule} (${finding.impact}) on ${where}: ${finding.target}\n    ${finding.html}`;
}
