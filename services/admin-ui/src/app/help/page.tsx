import { ExternalLink } from "lucide-react";
import type { Metadata } from "next";
import type { ReactNode } from "react";

import { CopyValue } from "@/components/CopyValue";
import { PageHeader } from "@/components/PageHeader";
import { ServiceStatus } from "@/components/ServiceStatus";
import { ShortcutList, SingleKeyToggle } from "@/components/ShortcutsDialog";
import { serviceStatus } from "@/lib/api";
import { authMode } from "@/lib/auth/config";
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
  const signedIn = authMode() === "oidc";
  const url = endpoint ?? "<mcp-url>";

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
            AI tools reach the catalogue through the MCP server, over Streamable HTTP. Point the tool at this
            endpoint:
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
          <Step title="Claude Code">
            <Code label="Claude Code command">{`claude mcp add --transport http opencg ${url}`}</Code>
            {signedIn ? (
              <p>
                Then run <code className="font-mono">/mcp</code>, choose <strong>opencg → Authenticate</strong>, and
                sign in.
              </p>
            ) : null}
          </Step>
          <Step title="Claude Desktop">
            <p>
              Claude Desktop reaches a remote server through the <code className="font-mono">mcp-remote</code> bridge,
              which needs Node.js. Add this entry to <code className="font-mono">claude_desktop_config.json</code>,
              then restart the app.
              {signedIn ? " A browser opens for you to sign in the first time it connects." : ""}
            </p>
            <Code label="Claude Desktop configuration">{`{ "mcpServers": { "opencg": { "command": "npx", "args": ["mcp-remote", "${url}"] } } }`}</Code>
          </Step>
          <Step title="Cursor">
            <p>
              Add this entry to <code className="font-mono">~/.cursor/mcp.json</code>, then restart Cursor.
              {signedIn ? " Cursor asks you to sign in the first time it connects." : ""}
            </p>
            <Code label="Cursor configuration">{`{ "mcpServers": { "opencg": { "url": "${url}" } } }`}</Code>
          </Step>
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

function Step({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-2 text-sm">
      <h3 className="font-medium">{title}</h3>
      {children}
    </div>
  );
}

/** A command or snippet. Wider than a phone, it scrolls, so it takes focus for the arrow keys. */
function Code({ label, children }: { label: string; children: string }) {
  return (
    <pre
      tabIndex={0}
      role="region"
      aria-label={label}
      className="overflow-x-auto rounded-md border bg-muted p-3 font-mono text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <code>{children}</code>
    </pre>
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
