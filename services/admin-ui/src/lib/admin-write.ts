// Client-side helper for every admin UI write to /api/proxy/**. It reports
// the outcome: a success toast on 2xx, the pipeline's own message on any
// other status, a fixed message when the policy service is down, and the
// existing sign-in redirect (401) and permission-denied message (403).
import { toast } from "sonner";

import { checkProxyAuth } from "@/lib/proxy-client";

export type AdminWriteResult<T> =
  | { ok: true; body: T | null }
  | {
      ok: false;
      kind: "signin" | "denied" | "error";
      status: number | null;
      message: string;
      action?: string;
    };

export interface AdminWriteOptions {
  /** What the user tried to do, e.g. "promote this relationship". */
  action: string;
  /** Success toast text; omit to show none. */
  success?: string;
  /** Show failures in an error toast (default true). */
  toastErrors?: boolean;
}

export const POLICY_UNAVAILABLE_MESSAGE =
  "Couldn't check your permissions because the policy service is unavailable. Nothing was changed; try again in a moment.";

const MAX_MESSAGE = 300;

function cap(text: string): string {
  const trimmed = text.trim();
  return trimmed.length > MAX_MESSAGE ? `${trimmed.slice(0, MAX_MESSAGE - 1)}…` : trimmed;
}

function nonEmpty(value: unknown): value is string {
  return typeof value === "string" && value.trim() !== "";
}

/** The operator-facing message for a non-2xx response body (design D2). */
export function errorMessage(bodyText: string, status: number, action: string): string {
  const fallback = `Couldn't ${action} (HTTP ${status}).`;
  let body: unknown;
  try {
    body = JSON.parse(bodyText);
  } catch {
    return fallback;
  }
  if (!body || typeof body !== "object") return fallback;
  const { detail, message, error } = body as { detail?: unknown; message?: unknown; error?: unknown };
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const { code, message: detailMessage } = detail as { code?: unknown; message?: unknown };
    if (code === "policy_unavailable") return POLICY_UNAVAILABLE_MESSAGE;
    if (nonEmpty(detailMessage)) return cap(detailMessage);
  }
  if (nonEmpty(detail)) return cap(detail);
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { loc?: unknown; msg?: unknown };
    if (nonEmpty(first?.msg)) {
      const loc = Array.isArray(first.loc) ? first.loc[first.loc.length - 1] : undefined;
      return cap(loc !== undefined && loc !== null && loc !== "" ? `${String(loc)}: ${first.msg}` : first.msg);
    }
  }
  if (nonEmpty(message)) return cap(message);
  if (nonEmpty(error)) return cap(error);
  return fallback;
}

/** Send a write through the admin UI proxy and report its outcome. */
export async function adminWrite<T = unknown>(
  url: string,
  init: RequestInit,
  opts: AdminWriteOptions,
): Promise<AdminWriteResult<T>> {
  const { action, success, toastErrors = true } = opts;
  const fail = (result: Extract<AdminWriteResult<T>, { ok: false }>) => {
    if (toastErrors && result.kind !== "signin") toast.error(result.message);
    return result;
  };

  let res: Response;
  try {
    res = await fetch(url, init);
  } catch {
    return fail({
      ok: false,
      kind: "error",
      status: null,
      message: `Couldn't ${action}: the admin UI server didn't respond.`,
    });
  }

  const auth = await checkProxyAuth(res, action);
  if (auth.kind === "signin") return { ok: false, kind: "signin", status: 401, message: "Sign in to continue." };
  if (auth.kind === "denied") {
    return fail({ ok: false, kind: "denied", status: 403, message: auth.message, action: auth.action });
  }

  const text = await res.text().catch(() => "");
  if (!res.ok) {
    return fail({ ok: false, kind: "error", status: res.status, message: errorMessage(text, res.status, action) });
  }

  let body: T | null = null;
  if (text.trim() !== "") {
    try {
      body = JSON.parse(text) as T;
    } catch {
      body = null;
    }
  }
  if (success) toast.success(success);
  return { ok: true, body };
}
