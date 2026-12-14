import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { navigate, toast } = vi.hoisted(() => ({
  navigate: vi.fn<(href: string) => void>(),
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("sonner", () => ({ toast }));
// Route checkProxyAuth's sign-in redirect to a spy: jsdom can't navigate.
vi.mock("@/lib/proxy-client", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/proxy-client")>();
  return {
    ...real,
    checkProxyAuth: (res: Response, action: string) => real.checkProxyAuth(res, action, navigate),
  };
});

const { adminWrite, POLICY_UNAVAILABLE_MESSAGE } = await import("./admin-write");

const fetchMock = vi.fn<typeof fetch>();
const ACTION = "promote this relationship";
const call = () =>
  adminWrite("/api/proxy/graph/edges/e1/promote", { method: "POST" }, { action: ACTION, success: "Relationship promoted" });

function json(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

beforeEach(() => {
  fetchMock.mockReset();
  navigate.mockReset();
  toast.success.mockReset();
  toast.error.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

async function expectError(res: Response, message: string, status: number | null = res.status) {
  fetchMock.mockResolvedValue(res);
  const result = await call();
  expect(result).toEqual({ ok: false, kind: "error", status, message });
  expect(toast.error).toHaveBeenCalledWith(message);
  expect(toast.success).not.toHaveBeenCalled();
}

describe("adminWrite", () => {
  it("200 with a body: returns it and shows the success toast", async () => {
    fetchMock.mockResolvedValue(json({ edge_id: "e1", state: "confirmed" }, 200));
    const result = await call();
    expect(result).toEqual({ ok: true, body: { edge_id: "e1", state: "confirmed" } });
    expect(toast.success).toHaveBeenCalledWith("Relationship promoted");
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("200 or 204 without a body: ok with a null body", async () => {
    fetchMock.mockResolvedValueOnce(new Response("", { status: 200 }));
    expect(await call()).toEqual({ ok: true, body: null });
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
    expect(await call()).toEqual({ ok: true, body: null });
    expect(toast.success).toHaveBeenCalledTimes(2);
  });

  it("omits the success toast when no success text is given", async () => {
    fetchMock.mockResolvedValue(json({}, 200));
    await adminWrite("/x", { method: "POST" }, { action: ACTION });
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("400 shows the pipeline's string detail", async () => {
    await expectError(json({ detail: "invalid edge state" }, 400), "invalid edge state");
  });

  it("401 starts sign-in and shows no toast", async () => {
    fetchMock.mockResolvedValue(json({ error: "unauthenticated" }, 401));
    const result = await call();
    expect(result).toMatchObject({ ok: false, kind: "signin", status: 401 });
    expect(navigate).toHaveBeenCalledWith(expect.stringMatching(/^\/api\/auth\/signin\?next=/));
    expect(toast.error).not.toHaveBeenCalled();
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("403 shows the permission-denied message for the named action", async () => {
    fetchMock.mockResolvedValue(json({ error: "permission_denied", action: "promote this relationship" }, 403));
    const result = await call();
    expect(result).toEqual({
      ok: false,
      kind: "denied",
      status: 403,
      action: "promote this relationship",
      message: "You don't have permission to promote this relationship.",
    });
    expect(toast.error).toHaveBeenCalledWith("You don't have permission to promote this relationship.");
    expect(navigate).not.toHaveBeenCalled();
  });

  it("404 shows the pipeline's string detail", async () => {
    await expectError(json({ detail: "edge not found" }, 404), "edge not found");
  });

  it("409 shows detail.message", async () => {
    await expectError(json({ detail: { code: "conflict", message: "edge already confirmed" } }, 409), "edge already confirmed");
  });

  it("422 invalid_arguments shows detail.message", async () => {
    await expectError(json({ detail: { code: "invalid_arguments", message: "type is required" } }, 422), "type is required");
  });

  it("422 validation array shows the field name and msg", async () => {
    await expectError(
      json({ detail: [{ loc: ["body", "reason"], msg: "Field required", type: "missing" }] }, 422),
      "reason: Field required",
    );
  });

  it("500 with a JSON error body shows its message", async () => {
    await expectError(json({ error: "upstream", message: "graph store failed" }, 500), "graph store failed");
  });

  it("500 with an HTML page falls back to the action and status", async () => {
    await expectError(
      new Response("<!DOCTYPE html><html><body>Internal Server Error</body></html>", {
        status: 500,
        headers: { "content-type": "text/html" },
      }),
      "Couldn't promote this relationship (HTTP 500).",
    );
  });

  it("503 policy_unavailable shows the fixed message, never the raw OPA text", async () => {
    await expectError(
      json({ detail: { code: "policy_unavailable", message: "ConnectError: opa:8181" } }, 503),
      POLICY_UNAVAILABLE_MESSAGE,
    );
    expect(JSON.stringify(toast.error.mock.calls)).not.toContain("opa:8181");
  });

  it("another 503 follows the normal message order", async () => {
    await expectError(json({ detail: "graph store unavailable" }, 503), "graph store unavailable");
  });

  it("caps long messages at 300 characters", async () => {
    fetchMock.mockResolvedValue(json({ detail: "x".repeat(1000) }, 400));
    const result = await call();
    expect(result.ok).toBe(false);
    expect(!result.ok && result.message.length).toBe(300);
  });

  it("a rejected fetch says the server didn't respond", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    const result = await call();
    expect(result).toEqual({
      ok: false,
      kind: "error",
      status: null,
      message: "Couldn't promote this relationship: the admin UI server didn't respond.",
    });
    expect(toast.error).toHaveBeenCalledWith(
      "Couldn't promote this relationship: the admin UI server didn't respond.",
    );
  });

  it("toastErrors: false returns the failure without a toast", async () => {
    fetchMock.mockResolvedValue(json({ detail: "entity not found" }, 404));
    const result = await adminWrite("/x", { method: "DELETE" }, { action: "tombstone this entity", toastErrors: false });
    expect(result).toMatchObject({ ok: false, message: "entity not found" });
    expect(toast.error).not.toHaveBeenCalled();
  });
});
