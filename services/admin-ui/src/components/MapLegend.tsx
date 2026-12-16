import Link from "next/link";

import { cn } from "@/lib/utils";

function Key({ label, dot, line, dashed }: { label: string; dot: string; line: string; dashed: boolean }) {
  return (
    <li className="inline-flex items-center gap-1.5">
      <span aria-hidden className={cn("h-2.5 w-2.5 rounded-full", dot)} />
      <svg aria-hidden width="20" height="6" className={line}>
        <line x1="0" y1="3" x2="20" y2="3" stroke="currentColor" strokeWidth="1.5" strokeDasharray={dashed ? "3 3" : undefined} />
      </svg>
      {label}
    </li>
  );
}

/** What the map's colours and line styles mean, and where candidates are reviewed. */
export function MapLegend({ className }: { className?: string }) {
  return (
    <div className={cn("flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-muted", className)}>
      <ul aria-label="Map key" className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <Key label="Confirmed" dot="bg-success" line="text-fg-muted" dashed={false} />
        <Key label="Candidate" dot="bg-warning" line="text-warning" dashed />
      </ul>
      <p>
        Candidate relationships were suggested by the extractor from your documents. Review them on the{" "}
        <Link href="/graph?tab=candidates" className="underline underline-offset-2 hover:text-fg">
          Candidates tab
        </Link>
        .
      </p>
    </div>
  );
}
