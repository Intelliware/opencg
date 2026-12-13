"use client";

import { Check, Copy } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useCopy } from "@/lib/use-copy";

export interface CopyValueProps {
  value: string;
  /** Names the value for the copy button, e.g. "MCP endpoint". */
  label: string;
}

/** A value to paste somewhere else, shown in full, with a copy button. */
export function CopyValue({ value, label }: CopyValueProps) {
  const { copied, copy } = useCopy(value);

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <code className="min-w-0 break-all rounded-md border bg-muted px-2 py-1.5 font-mono text-sm">{value}</code>
      {/* Named by its own text, so the name always contains what it shows. */}
      <Button type="button" variant="outline" size="sm" onClick={copy}>
        {copied ? <Check className="h-4 w-4" aria-hidden /> : <Copy className="h-4 w-4" aria-hidden />}
        {copied ? "Copied" : "Copy"}
        <span className="sr-only"> {label}</span>
      </Button>
      <span role="status" className="sr-only">
        {copied ? `${label} copied` : ""}
      </span>
    </div>
  );
}
