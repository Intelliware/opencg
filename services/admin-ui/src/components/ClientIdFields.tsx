"use client";

import { useId } from "react";

import { Input } from "@/components/ui/input";
import type { ClientIdChoice } from "@/lib/mcp-clients";

export interface ClientIdFieldsProps {
  value: ClientIdChoice;
  onChange: (value: ClientIdChoice) => void;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/**
 * A client ID and callback port from the administrator, for identity providers
 * that refuse self-registration. The values stay in this page's state: never
 * in the URL, stored or sent.
 */
export function ClientIdFields({ value, onChange, open, onOpenChange }: ClientIdFieldsProps) {
  const idField = useId();
  const portField = useId();
  return (
    <details
      open={open}
      onToggle={(event) => onOpenChange((event.currentTarget as HTMLDetailsElement).open)}
      className="rounded-md border p-3 text-sm"
    >
      <summary className="cursor-pointer font-medium">My administrator gave me a client ID</summary>
      <div className="mt-3 space-y-3">
        <p className="text-fg-muted">
          Some identity providers don&rsquo;t let AI tools register themselves. Then your tool needs a client ID that
          an administrator created for it, and sign-in fails with a <code className="font-mono">403</code> from{" "}
          <code className="font-mono">/clients-registrations/</code> without one. Enter it here and every
          configuration below uses it. These values stay in your browser.
        </p>
        <div className="flex flex-wrap gap-3">
          <label htmlFor={idField} className="flex min-w-0 flex-1 basis-56 flex-col gap-1">
            <span className="font-medium">Client ID</span>
            <Input
              id={idField}
              value={value.clientId}
              autoComplete="off"
              spellCheck={false}
              placeholder="opencg-claude-code"
              onChange={(event) => onChange({ ...value, clientId: event.target.value })}
            />
          </label>
          <label htmlFor={portField} className="flex w-36 flex-col gap-1">
            <span className="font-medium">Callback port</span>
            <Input
              id={portField}
              value={value.port}
              inputMode="numeric"
              autoComplete="off"
              placeholder="33418"
              onChange={(event) => onChange({ ...value, port: event.target.value.replace(/\D/g, "").slice(0, 5) })}
            />
          </label>
        </div>
        <p className="text-xs text-fg-muted">
          The port is the one in the client&rsquo;s redirect URI, for Claude Code and Claude Desktop. Each tab lists
          the redirect URIs to check with your administrator.
        </p>
      </div>
    </details>
  );
}
