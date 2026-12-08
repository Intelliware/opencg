"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { PermissionDenied } from "@/components/PermissionDenied";
import { RUN_NOW_INPUT_ID, RUN_NOW_SECTION_ID } from "@/lib/nav";
import { checkProxyAuth } from "@/lib/proxy-client";

export function RunNowPanel() {
  const router = useRouter();
  const [repoUrl, setRepoUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [denied, setDenied] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  // The palette's "Start a git ingestion run" lands here from another page
  // with the hash. An App Router transition does not reliably focus a hash
  // target, so the form does it when it mounts (design D5).
  useEffect(() => {
    if (window.location.hash === `#${RUN_NOW_SECTION_ID}`) input.current?.focus();
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const candidate = repoUrl.trim();
    // The ingestion service is the authority on which URLs are allowed
    // (https/ssh/git, public hosts, configured local roots); show its reason.
    if (!candidate) {
      setError("Enter a repository URL.");
      return;
    }
    setBusy(true);
    setError(null);
    setDenied(null);
    const res = await fetch("/api/proxy/ingestion/git/run", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ repo_url: candidate }),
    });
    setBusy(false);
    const auth = await checkProxyAuth(res, "start an ingestion run");
    if (auth.kind === "signin") return;
    if (auth.kind === "denied") {
      setDenied(auth.action);
      toast.error(auth.message);
      return;
    }
    if (!res.ok) {
      const body = (await res.json().catch(() => ({}))) as { error?: string };
      const message = body.error ?? `Run failed (${res.status})`;
      setError(message);
      toast.error(message);
      return;
    }
    toast.success("Ingestion run started");
    setRepoUrl("");
    router.refresh();
  };

  return (
    <Card id={RUN_NOW_SECTION_ID} className="scroll-mt-16">
      <CardContent className="p-3">
        {/* Field above button on a phone, side by side from 640 px. */}
        <form onSubmit={submit} className="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center">
          <Input
            ref={input}
            id={RUN_NOW_INPUT_ID}
            type="text"
            name="repo_url"
            aria-label="Repository URL"
            value={repoUrl}
            onChange={(e) => setRepoUrl(e.target.value)}
            placeholder="https://github.com/owner/repo"
            autoComplete="off"
            spellCheck={false}
            className="flex-1"
          />
          <Button type="submit" disabled={busy} className={busy ? "cursor-wait" : ""}>
            {busy ? "Starting…" : "Run now"}
          </Button>
          {error ? (
            <span className="text-xs text-danger-fg sm:self-center">
              {error}
            </span>
          ) : null}
        </form>
        {denied ? <PermissionDenied action={denied} className="mt-3" /> : null}
      </CardContent>
    </Card>
  );
}
