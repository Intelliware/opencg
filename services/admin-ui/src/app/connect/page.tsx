import Link from "next/link";
import type { Metadata } from "next";
import { ShieldAlert } from "lucide-react";

import { CopyValue } from "@/components/CopyValue";
import { McpClientTabs } from "@/components/McpClientTabs";
import { PageHeader } from "@/components/PageHeader";
import { authMode, deploymentEnvironment } from "@/lib/auth/config";
import { clientFromParam, type ConnectSettings } from "@/lib/mcp-clients";
import { mcpEndpoint } from "@/lib/mcp";
import { PAGES } from "@/lib/pages";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.connect.title };

/**
 * How to connect each MCP client to this deployment, built from settings the
 * admin UI already has, so it works where the admin UI runs air-gapped.
 */
export default async function ConnectPage({ searchParams }: { searchParams: Promise<{ client?: string }> }) {
  const params = await searchParams;
  const settings: ConnectSettings = {
    endpoint: mcpEndpoint(process.env.OPENCG__MCP__PUBLIC_URL),
    mode: authMode(),
    environment: deploymentEnvironment(),
  };

  return (
    <>
      <PageHeader {...PAGES.connect} />
      <div className="max-w-3xl space-y-8">
        <section aria-labelledby="endpoint-heading" className="space-y-3">
          <h2 id="endpoint-heading" className="text-lg font-semibold">
            The MCP endpoint
          </h2>
          <p className="text-sm text-fg-muted">
            AI tools reach openCG&rsquo;s catalogue through its MCP server, over Streamable HTTP, and see only what
            your account may read.
          </p>
          {settings.endpoint ? (
            <CopyValue value={settings.endpoint} label="MCP endpoint" />
          ) : (
            <p className="rounded-md border bg-surface-subtle p-3 text-sm">
              This admin UI hasn&rsquo;t been told the MCP server&rsquo;s address. It is the server&rsquo;s base URL
              followed by <code className="font-mono">/mcp</code>: on a default local stack,{" "}
              <code className="font-mono">http://localhost:8181/mcp</code>. Set{" "}
              <code className="font-mono">OPENCG__MCP__PUBLIC_URL</code> for this page to fill it in; until then the
              configurations show <code className="font-mono">&lt;mcp-url&gt;</code>.
            </p>
          )}
          {settings.mode === "none" ? (
            <div
              role="note"
              className="flex items-start gap-2 rounded-md border border-warning/50 bg-warning-subtle px-3 py-2 text-sm text-warning-fg"
            >
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              <p>
                This stack is unauthenticated, so AI tools connect without signing in. Keep it on this machine: never
                expose it to a network.
              </p>
            </div>
          ) : (
            <p className="text-sm text-fg-muted">
              The first time a tool connects, it opens your identity provider&rsquo;s sign-in page.
            </p>
          )}
        </section>

        <section aria-labelledby="tools-heading" className="space-y-3">
          <h2 id="tools-heading" className="text-lg font-semibold">
            Your AI tool
          </h2>
          <McpClientTabs settings={settings} initialClient={clientFromParam(params.client)} />
        </section>

        <p className="text-sm text-fg-muted">
          Can&rsquo;t connect? Check that the services are answering on{" "}
          <Link href="/help#status" className="text-primary underline underline-offset-2">
            Help and status
          </Link>
          .
        </p>
      </div>
    </>
  );
}
