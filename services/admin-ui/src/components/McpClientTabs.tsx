"use client";

import { useState, type ReactNode } from "react";
import { AlertTriangle } from "lucide-react";

import { ClientIdFields } from "@/components/ClientIdFields";
import { CodeSnippet } from "@/components/CodeSnippet";
import { CopyValue } from "@/components/CopyValue";
import { InstallButton } from "@/components/InstallButton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  CHATGPT_PLUGINS_URL,
  DISPLAY_NAME,
  MCP_CLIENTS,
  URL_PLACEHOLDER,
  apiKeyOffered,
  claudeAiInstallLink,
  claudeCodeCommand,
  claudeDesktopConfig,
  cloudReachabilityProblem,
  cursorConfig,
  cursorInstallLink,
  redirectUris,
  selfRegistrationLikely,
  vscodeConfig,
  vscodeInstallLink,
  type ClientIdChoice,
  type ConnectSettings,
  type McpClientId,
} from "@/lib/mcp-clients";

const NO_ENDPOINT = "Set OPENCG__MCP__PUBLIC_URL first, so the button knows where openCG is.";
const CHECK_PROMPT = "Using opencg, what does the catalogue say about <a topic you work on>?";

function Mono({ children }: { children: ReactNode }) {
  // File paths and URLs have no spaces; they break anywhere rather than widen a phone.
  return <code className="break-all font-mono">{children}</code>;
}

function Steps({ children }: { children: ReactNode }) {
  return <ol className="list-decimal space-y-3 pl-5 marker:text-fg-muted">{children}</ol>;
}

function Step({ children }: { children: ReactNode }) {
  return <li className="space-y-2 pl-1">{children}</li>;
}

function Heading({ children }: { children: ReactNode }) {
  return <h3 className="text-sm font-medium">{children}</h3>;
}

function Redirects({ client, choice, show }: { client: McpClientId; choice: ClientIdChoice; show: boolean }) {
  const uris = redirectUris(client, choice);
  if (!show || !uris.length) return null;
  return (
    <p className="text-xs text-fg-muted">
      Redirect URI{uris.length > 1 ? "s" : ""} the client must allow:{" "}
      {uris.map((uri, i) => (
        <span key={uri}>
          {i ? " and " : ""}
          <Mono>{uri}</Mono>
        </span>
      ))}
    </p>
  );
}

function CloudWarning({ problem, client, mode }: { problem: string | null; client: string; mode: string }) {
  if (!problem) return null;
  return (
    <div role="note" className="flex gap-2 rounded-md border border-warning/50 bg-warning-subtle p-3 text-sm text-warning-fg">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div className="space-y-1">
        <p>
          <strong>{client} can&rsquo;t reach this address.</strong> {problem} {client} connects from its own servers,
          so it needs an HTTPS address on the public internet.
        </p>
        {mode === "none" ? (
          <p>An unauthenticated stack must stay on this machine, so it can&rsquo;t be connected to {client}.</p>
        ) : (
          <p>
            Expose the MCP server over HTTPS and set <Mono>OPENCG__MCP__PUBLIC_URL</Mono> to it; with the bundled
            Keycloak, expose it too and set <Mono>OPENCG__KEYCLOAK__PUBLIC_URL</Mono>.
          </p>
        )}
      </div>
    </div>
  );
}

function CheckStep() {
  return (
    <Step>
      <p>Check it worked: in a new chat, ask</p>
      <p className="rounded-md bg-muted px-3 py-2 italic">&ldquo;{CHECK_PROMPT}&rdquo;</p>
    </Step>
  );
}

function ApiKeyVariant({ code, label }: { code: string; label: string }) {
  return (
    <details className="rounded-md border p-3">
      <summary className="cursor-pointer">Require an API key instead (dev only)</summary>
      <div className="mt-2 space-y-2">
        <p>
          Create a key with <Mono>make api-key NAME=&lt;name&gt;</Mono>, then use this, with the key in place of{" "}
          <Mono>&lt;api-key&gt;</Mono>.
        </p>
        <CodeSnippet label={label} code={code} />
      </div>
    </details>
  );
}

export interface McpClientTabsProps {
  settings: ConnectSettings;
  initialClient: McpClientId;
  /** Start with the client ID fields filled in (stories). */
  initialChoice?: ClientIdChoice;
}

/**
 * One tab per MCP client, each leading with its install button where the client
 * has one, then the steps by hand. The open tab is `?client=` in the URL.
 */
export function McpClientTabs({ settings, initialClient, initialChoice }: McpClientTabsProps) {
  const [client, setClient] = useState<McpClientId>(initialClient);
  const [choice, setChoice] = useState<ClientIdChoice>(initialChoice ?? { clientId: "", port: "" });
  const [idOpen, setIdOpen] = useState(Boolean(initialChoice) || !selfRegistrationLikely(settings.environment));

  const oidc = settings.mode === "oidc";
  const withClientId = oidc && idOpen;
  const given = withClientId ? choice : undefined;
  const apiKey = apiKeyOffered(settings);
  const endpoint = settings.endpoint;
  const cloudProblem = cloudReachabilityProblem(endpoint);
  const noEndpoint = endpoint ? null : NO_ENDPOINT;

  const select = (value: string) => {
    const next = MCP_CLIENTS.find((c) => c.id === value)?.id ?? "claude-code";
    setClient(next);
    const qs = new URLSearchParams(window.location.search);
    qs.set("client", next);
    window.history.replaceState(null, "", `${window.location.pathname}?${qs}`);
  };

  return (
    <div className="space-y-4">
      {oidc ? <ClientIdFields value={choice} onChange={setChoice} open={idOpen} onOpenChange={setIdOpen} /> : null}

      <Tabs value={client} onValueChange={select} activationMode="manual">
        {/* The tabs scroll sideways on a phone rather than widening the page. */}
        <div className="max-w-full overflow-x-auto">
          <TabsList aria-label="AI tools" className="inline-flex w-max">
            {MCP_CLIENTS.map((c) => (
              <TabsTrigger key={c.id} value={c.id}>
                {c.name}
              </TabsTrigger>
            ))}
          </TabsList>
        </div>

        <TabsContent value="claude-code" className="space-y-3 text-sm">
          <Steps>
            <Step>
              <p>Run this in a terminal:</p>
              <CodeSnippet label="Claude Code command" code={claudeCodeCommand(settings, given)} />
              <Redirects client="claude-code" choice={choice} show={withClientId} />
              {apiKey ? (
                <ApiKeyVariant label="Claude Code command with an API key" code={claudeCodeCommand(settings, undefined, true)} />
              ) : null}
            </Step>
            {oidc ? (
              <Step>
                <p>
                  Start <Mono>claude</Mono>, run <Mono>/mcp</Mono>, choose <strong>opencg → Authenticate</strong>, and
                  sign in.
                </p>
              </Step>
            ) : null}
            <Step>
              <p>
                Check it with <Mono>claude mcp get opencg</Mono>: it should say <strong>Connected</strong>. Add{" "}
                <Mono>--scope user</Mono> to the first command to use openCG in every project.
              </p>
            </Step>
          </Steps>
        </TabsContent>

        <TabsContent value="claude-desktop" className="space-y-4 text-sm">
          <p>
            Claude Desktop shares your claude.ai connectors. If openCG is reachable from the internet, use{" "}
            <button type="button" onClick={() => select("claude-ai")} className="text-primary underline underline-offset-2">
              the claude.ai tab
            </button>
            &rsquo;s <strong>Add to Claude</strong> button and the connector appears in Claude Desktop too. Otherwise,
            add it on this computer:
          </p>
          <Steps>
            <Step>
              <p>
                Open <Mono>claude_desktop_config.json</Mono>: on macOS{" "}
                <Mono>~/Library/Application Support/Claude/claude_desktop_config.json</Mono>, on Windows{" "}
                <Mono>%APPDATA%\Claude\claude_desktop_config.json</Mono>.
              </p>
            </Step>
            <Step>
              <p>
                Add this entry. It reaches openCG through the <Mono>mcp-remote</Mono> bridge, which needs Node.js.
              </p>
              <CodeSnippet label="Claude Desktop configuration" code={claudeDesktopConfig(settings, given)} />
              <Redirects client="claude-desktop" choice={choice} show={withClientId} />
            </Step>
            <Step>
              <p>
                Restart Claude Desktop.{oidc ? " A browser opens for you to sign in the first time it connects." : ""}
              </p>
            </Step>
            <CheckStep />
          </Steps>
        </TabsContent>

        <TabsContent value="cursor" className="space-y-4 text-sm">
          <InstallButton
            label="Add to Cursor"
            href={endpoint ? cursorInstallLink(endpoint, given) : "#"}
            disabledReason={noEndpoint}
          />
          <Heading>Or add it by hand</Heading>
          <Steps>
            <Step>
              <p>
                Add this to <Mono>.cursor/mcp.json</Mono> (this project) or <Mono>~/.cursor/mcp.json</Mono> (every
                project), then reload Cursor.
              </p>
              <CodeSnippet label="Cursor configuration" code={cursorConfig(settings, given)} />
              <Redirects client="cursor" choice={choice} show={withClientId} />
              {apiKey ? <ApiKeyVariant label="Cursor configuration with an API key" code={cursorConfig(settings, undefined, true)} /> : null}
            </Step>
            {oidc ? (
              <Step>
                <p>Cursor asks you to sign in the first time it connects.</p>
              </Step>
            ) : null}
            <CheckStep />
          </Steps>
        </TabsContent>

        <TabsContent value="vscode" className="space-y-4 text-sm">
          <div className="flex flex-wrap items-start gap-2">
            <InstallButton
              label="Install in VS Code"
              href={endpoint ? vscodeInstallLink(endpoint, given) : "#"}
              disabledReason={noEndpoint}
            />
            <InstallButton
              label="Install in VS Code Insiders"
              variant="outline"
              href={endpoint ? vscodeInstallLink(endpoint, given, true) : "#"}
              disabledReason={noEndpoint}
            />
          </div>
          <p className="text-fg-muted">VS Code shows the server for you to review before it installs it.</p>
          <Heading>Or add it by hand</Heading>
          <Steps>
            <Step>
              <p>
                Add this to <Mono>.vscode/mcp.json</Mono> in your workspace, or to your user profile with the{" "}
                <strong>MCP: Open User Configuration</strong> command.
              </p>
              <CodeSnippet label="VS Code configuration" code={vscodeConfig(settings, given)} />
              <Redirects client="vscode" choice={choice} show={withClientId} />
              {apiKey ? <ApiKeyVariant label="VS Code configuration with an API key" code={vscodeConfig(settings, undefined, true)} /> : null}
            </Step>
            {oidc ? (
              <Step>
                <p>
                  When VS Code shows <strong>Authentication required</strong> above the server, choose{" "}
                  <strong>Authenticate</strong> and sign in.
                </p>
              </Step>
            ) : null}
            <CheckStep />
          </Steps>
        </TabsContent>

        <TabsContent value="claude-ai" className="space-y-4 text-sm">
          <CloudWarning problem={cloudProblem} client="claude.ai" mode={settings.mode} />
          <InstallButton
            label="Add to Claude"
            href={endpoint ? claudeAiInstallLink(endpoint) : "#"}
            disabledReason={cloudProblem}
          />
          <Steps>
            <Step>
              <p>
                <strong>Add to Claude</strong> opens claude.ai&rsquo;s <strong>Add custom connector</strong> dialog with
                the name and address filled in. Check them: claude.ai says they came from a link.
              </p>
            </Step>
            {oidc ? (
              <Step>
                <p>
                  Under the OAuth settings, choose <strong>Your own OAuth client</strong> and enter the client ID and
                  secret your administrator created for claude.ai.
                </p>
                <Redirects client="claude-ai" choice={choice} show />
              </Step>
            ) : null}
            <Step>
              <p>
                Click <strong>Add</strong>, then <strong>Connect</strong>, and sign in. On a Team or Enterprise plan an
                Owner adds the connector for the organisation, and members connect with their own account.
              </p>
            </Step>
            <CheckStep />
          </Steps>
        </TabsContent>

        <TabsContent value="chatgpt" className="space-y-4 text-sm">
          <CloudWarning problem={cloudProblem} client="ChatGPT" mode={settings.mode} />
          <InstallButton label="Open ChatGPT Plugins" href={CHATGPT_PLUGINS_URL} disabledReason={cloudProblem} />
          <p className="text-fg-muted">
            ChatGPT has no install link, so the button opens its plugins page. Copy these into its form:
          </p>
          <div className="space-y-2">
            <CopyValue value={DISPLAY_NAME} label="Name for ChatGPT" />
            <CopyValue value={endpoint ?? URL_PLACEHOLDER} label="Server URL for ChatGPT" />
          </div>
          <Steps>
            <Step>
              <p>
                On ChatGPT&rsquo;s plugins page, select <strong>+</strong>, then <strong>Add custom MCP server</strong>.
                Enter the name and the server URL.
              </p>
            </Step>
            <Step>
              <p>
                {oidc ? (
                  <>
                    Choose <strong>OAuth</strong>, and enter the client ID and secret your administrator created for
                    ChatGPT.
                  </>
                ) : (
                  <>
                    Choose <strong>OAuth</strong>.
                  </>
                )}
              </p>
            </Step>
            <Step>
              <p>
                Tick the risk acknowledgement, select <strong>Create as a plugin</strong>, install it, and sign in. In a
                Business or Enterprise workspace you may need an admin&rsquo;s permission to add MCP servers.
              </p>
            </Step>
            <CheckStep />
          </Steps>
        </TabsContent>

        <TabsContent value="other" className="space-y-3 text-sm">
          <p>Any MCP client that speaks Streamable HTTP can connect. Point it at:</p>
          <CopyValue value={endpoint ?? URL_PLACEHOLDER} label="MCP endpoint for other clients" />
          {oidc ? (
            <p>
              The endpoint is an OAuth 2.1 protected resource, as the MCP authorization specification describes. It
              publishes <Mono>/.well-known/oauth-protected-resource</Mono>, which sends the client to your identity
              provider to sign in. If the provider refuses self-registration, give the client the client ID above.
            </p>
          ) : (
            <p>
              The endpoint needs no sign-in on this stack.
              {apiKey ? (
                <>
                  {" "}
                  To require a key, create one with <Mono>make api-key NAME=&lt;name&gt;</Mono> and send{" "}
                  <Mono>Authorization: Bearer &lt;api-key&gt;</Mono>.
                </>
              ) : null}
            </p>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
