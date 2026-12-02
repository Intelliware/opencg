import { ShieldAlert } from "lucide-react";

// Shown on every page while OPENCG__AUTH__MODE=none.
export function UnauthenticatedBanner() {
  return (
    <div
      role="status"
      className="mb-4 flex items-start gap-2 rounded-md border border-warning/40 bg-warning-subtle px-3 py-2 text-sm text-warning-fg"
    >
      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <p>
        <strong>Unauthenticated mode — local use only.</strong> Anyone who can reach this
        page can delete content and start ingestion runs. Set{" "}
        <code className="font-mono">OPENCG__AUTH__MODE=oidc</code> and sign in through your
        identity provider before exposing it (see <code className="font-mono">docs/OPERATIONS.md</code>).
      </p>
    </div>
  );
}
