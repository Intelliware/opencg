import { cn } from "@/lib/utils";

export type ServiceHealth = "answering" | "not-answering" | "unknown";

export interface ServiceStatusItem {
  name: string;
  /** What it does, so the status means something to a newcomer. */
  role: string;
  state: ServiceHealth;
}

const LABEL: Record<ServiceHealth, string> = {
  answering: "Answering",
  "not-answering": "Not answering",
  unknown: "Unknown",
};

// The dot repeats the word; the word is what carries the meaning.
const DOT: Record<ServiceHealth, string> = {
  answering: "bg-success",
  "not-answering": "bg-danger",
  unknown: "border border-border-strong",
};

const TEXT: Record<ServiceHealth, string> = {
  answering: "text-success-fg",
  "not-answering": "text-danger-fg",
  unknown: "text-fg-muted",
};

/** Whether each backing service answered the admin UI just now. */
export function ServiceStatus({ services }: { services: ServiceStatusItem[] }) {
  return (
    <ul className="divide-y rounded-lg border bg-card">
      {services.map((service) => (
        <li key={service.name} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3">
          <div className="min-w-0">
            <p className="text-sm font-medium">{service.name}</p>
            <p className="text-xs text-fg-muted">{service.role}</p>
          </div>
          <span className={cn("inline-flex items-center gap-2 text-sm font-medium", TEXT[service.state])}>
            <span aria-hidden className={cn("h-2.5 w-2.5 rounded-full", DOT[service.state])} />
            {LABEL[service.state]}
          </span>
        </li>
      ))}
    </ul>
  );
}
