import { cn } from "@/lib/utils";

export interface UserBadgeProps {
  /** The signed-in principal (preferred_username, or sub). */
  principal: string;
  roles: string[];
  /** The caller's tenant, shown after the roles. Omitted when the token carries none. */
  tenant?: string;
  /** Avatar only, for the 52 px rail. The name and roles move to the tooltip. */
  compact?: boolean;
  className?: string;
}

export const rolesText = (roles: string[]): string => (roles.length > 0 ? roles.join(", ") : "no roles");

/** Roles, then the tenant when there is one: `admin, reader · acme`. */
export const rolesAndTenantText = (roles: string[], tenant?: string): string =>
  tenant ? `${rolesText(roles)} · ${tenant}` : rolesText(roles);

/**
 * The signed-in user, shown inside the user menu's trigger. It is presentational:
 * the accessible name belongs to the button around it, because a label on this
 * `div` names nothing (axe `aria-prohibited-attr`) and would not reach the
 * button anyway (design D4).
 */
export function UserBadge({ principal, roles, tenant, compact = false, className }: UserBadgeProps) {
  const roleText = rolesAndTenantText(roles, tenant);
  return (
    <span className={cn("flex min-w-0 items-center gap-2", className)}>
      <span
        aria-hidden
        className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-secondary text-xs font-semibold uppercase text-foreground"
      >
        {principal.slice(0, 1) || "?"}
      </span>
      {compact ? null : (
        <span className="min-w-0 text-left">
          <span className="block truncate text-xs font-medium text-foreground">{principal}</span>
          <span className="block truncate text-xs text-fg-muted">{roleText}</span>
        </span>
      )}
    </span>
  );
}
