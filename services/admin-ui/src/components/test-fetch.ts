// Test helper: answers `GET /api/proxy/sandbox/models` with a model list and everything else with `other`.
import { vi } from "vitest";
import type { SandboxModel } from "@opencg/shared";

import { MODELS } from "./fixtures-sandbox";

export function stubFetch(other: Response | (() => Response), models: readonly SandboxModel[] = MODELS) {
  const mock = vi.fn((url: string, init?: RequestInit) => {
    void init;
    if (url.endsWith("/sandbox/models")) return Promise.resolve(Response.json(models));
    return Promise.resolve(typeof other === "function" ? other() : other);
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

/** The calls that were not the model list. */
export const nonModelCalls = (mock: ReturnType<typeof stubFetch>) => mock.mock.calls.filter((c) => !String(c[0]).endsWith("/sandbox/models"));

/** The JSON body of the first call that was not the model list. */
export const sentBody = (mock: ReturnType<typeof stubFetch>): Record<string, unknown> => JSON.parse(String(nonModelCalls(mock)[0][1]?.body));
