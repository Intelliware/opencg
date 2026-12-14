import { ExternalLink } from "lucide-react";
import Link from "next/link";
import type { Metadata } from "next";
import type { ReactNode } from "react";

import { CopyValue } from "@/components/CopyValue";
import { PageHeader } from "@/components/PageHeader";
import { ServiceStatus } from "@/components/ServiceStatus";
import { ShortcutList, SingleKeyToggle } from "@/components/ShortcutsDialog";
import { serviceStatus } from "@/lib/api";
import { pageRead } from "@/lib/auth/interrupts";
import { mcpEndpoint } from "@/lib/mcp";
import { PAGES } from "@/lib/pages";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.help.title };

const DOCS = "https://github.com/Intelliware/opencg/blob/main/docs";

/**
 * Guidance that works where the admin UI runs, which can be air-gapped: the
 * image ships no docs/, so the error states and the user menu link here
 * (design D9a). Built only from reads the admin UI already makes.
 */
export default async function HelpPage() {
  const status = await pageRead(() => serviceStatus());
  const endpoint = mcpEndpoint(process.env.OPENCG__MCP__PUBLIC_URL);

  return (
    <>
      <PageHeader {...PAGES.help} />
      <div className="max-w-3xl space-y-10">
        <Section id="status" title="Service status">
          <p className="text-sm text-fg-muted">Checked when this page loaded. Reload it to check again.</p>
          <ServiceStatus
            services={[
              { name: "Pipeline", role: "Retrieval, the catalogue and the knowledge graph", state: status.pipeline },
              { name: "Ingestion", role: "Connectors and ingestion runs", state: status.ingestion },
            ]}
          />
        </Section>

        <Section id="connect" title="Connect an AI tool">
          <p className="text-sm text-fg-muted">
            AI tools reach the catalogue through the MCP server, over Streamable HTTP, at this endpoint:
          </p>
          {endpoint ? (
            <CopyValue value={endpoint} label="MCP endpoint" />
          ) : (
            <p className="rounded-md border bg-surface-subtle p-3 text-sm">
              This admin UI has not been told the MCP server&rsquo;s address. It is the server&rsquo;s base URL
              followed by <code className="font-mono">/mcp</code>: on a default local stack,{" "}
              <code className="font-mono">http://localhost:8181/mcp</code>. Set{" "}
              <code className="font-mono">OPENCG__MCP__PUBLIC_URL</code> for the admin UI to show it here.
            </p>
          )}
          <p className="text-sm">
            <Link href="/connect" className="text-primary underline underline-offset-2">
              Step-by-step instructions for your AI tool
            </Link>
            , with one-click installs for Claude, VS Code and Cursor.
          </p>
        </Section>

        <Section id="shortcuts" title="Keyboard shortcuts">
          <ShortcutList />
          <SingleKeyToggle />
        </Section>

        <Section id="docs" title="More documentation">
          <ul className="space-y-2 text-sm">
            <li>
              <External href={`${DOCS}/DEMO.md#3-connect-an-ai-tool`}>Connecting an AI tool, step by step</External>
            </li>
            <li>
              <External href={`${DOCS}/OPERATIONS.md#running-stack`}>Checking and troubleshooting a running stack</External>
            </li>
          </ul>
        </Section>
      </div>
    </>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-heading`} className="scroll-mt-16 space-y-3">
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

/** Hosted documentation, marked as leaving the admin UI. */
function External({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 rounded text-primary underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {children}
      <ExternalLink className="h-3.5 w-3.5" aria-hidden />
      <span className="sr-only">(external, opens GitHub in a new tab)</span>
    </a>
  );
}
