"use client";

import { useEffect, useState } from "react";
import type { SandboxModel } from "@opencg/shared";

/** The model to preselect: the default when it is available, else the first available one (design D9). */
export function preselectModel(models: readonly SandboxModel[]): string | null {
  return (models.find((m) => m.default && m.available) ?? models.find((m) => m.available))?.id ?? null;
}

/** Why a model can't be chosen, in words. */
export const UNAVAILABLE_REASON: Record<string, string> = {
  not_configured: "not configured",
  no_tool_calling: "no tool calling",
};

export type ModelsStatus = "loading" | "ready" | "error";

/**
 * Loads `GET /sandbox/models` once through the proxy and keeps the choice in tab state.
 * A failed load leaves the list empty and the page sends no `model`, so the pipeline
 * applies the tenant's default (and its own refusal, if there is none).
 */
export function useSandboxModels(initial?: readonly SandboxModel[]): {
  models: readonly SandboxModel[];
  status: ModelsStatus;
  modelId: string | null;
  setModelId: (id: string) => void;
} {
  const [models, setModels] = useState<readonly SandboxModel[]>(initial ?? []);
  const [status, setStatus] = useState<ModelsStatus>(initial ? "ready" : "loading");
  const [chosen, setChosen] = useState<string | null>(null);

  useEffect(() => {
    if (initial) return;
    const controller = new AbortController();
    (async () => {
      try {
        const response = await fetch("/api/proxy/sandbox/models", { signal: controller.signal });
        const body: unknown = response.ok ? await response.json() : null;
        if (!Array.isArray(body)) throw new Error("no model list");
        setModels(body as SandboxModel[]);
        setStatus("ready");
      } catch {
        if (!controller.signal.aborted) setStatus("error");
      }
    })();
    return () => controller.abort();
  }, [initial]);

  const modelId = chosen && models.some((m) => m.id === chosen && m.available) ? chosen : preselectModel(models);
  return { models, status, modelId, setModelId: setChosen };
}
