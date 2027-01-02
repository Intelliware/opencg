import * as React from "react"

import { cn } from "@/lib/utils"

/**
 * An on/off switch: a native checkbox with `role="switch"`, so it keeps the
 * browser's keyboard and form behaviour. Label it with `<label htmlFor>`.
 */
function Switch({
  className,
  ...props
}: Omit<React.ComponentProps<"input">, "type" | "role">) {
  return (
    <span className={cn("relative inline-flex shrink-0", className)}>
      <input
        type="checkbox"
        role="switch"
        className="peer absolute inset-0 z-10 cursor-pointer opacity-0"
        {...props}
      />
      <span
        aria-hidden
        className="h-6 w-11 rounded-full border border-border-strong bg-muted transition-colors peer-checked:border-brand peer-checked:bg-brand peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-background"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-fg-muted shadow-1 transition-transform peer-checked:translate-x-5 peer-checked:bg-fg-on-brand"
      />
    </span>
  )
}

export { Switch }
