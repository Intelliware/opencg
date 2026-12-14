// The pipeline answers 503 {"detail": {"code": "policy_unavailable"}} when it
// can't reach its access policy. Graph pages show that as an outage, never as
// an empty result. Client-safe: no server-only imports.

export const POLICY_UNAVAILABLE_MESSAGE =
  "The access policy is unavailable, so graph data can't be shown. Try again shortly.";

export class PolicyUnavailableError extends Error {
  constructor() {
    super(POLICY_UNAVAILABLE_MESSAGE);
    this.name = "PolicyUnavailableError";
  }
}

export async function isPolicyUnavailable(res: Response): Promise<boolean> {
  if (res.status !== 503) return false;
  const body = (await res.clone().json().catch(() => null)) as
    | { code?: string; detail?: { code?: string } }
    | null;
  return (body?.detail?.code ?? body?.code) === "policy_unavailable";
}

/** Throw PolicyUnavailableError for a policy-outage response. */
export async function throwIfPolicyUnavailable(res: Response): Promise<void> {
  if (await isPolicyUnavailable(res)) throw new PolicyUnavailableError();
}
