import { fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useSandboxModels, preselectModel } from "@/lib/sandbox-models";

import { MODELS, MODELS_ONE_UNAVAILABLE, ONE_MODEL } from "./fixtures-sandbox";
import { ModelPicker } from "./ModelPicker";

afterEach(() => vi.restoreAllMocks());

describe("ModelPicker", () => {
  it("shows one model as text, not a select", () => {
    render(<ModelPicker models={ONE_MODEL} value="gemma_cloud" onChange={() => {}} />);
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByTestId("model-single")).toHaveTextContent("Gemma 4 31B (Ollama Cloud)");
  });

  it("lists several, tags the default and reports a change", () => {
    const onChange = vi.fn();
    render(<ModelPicker models={MODELS} value="gemma_cloud" onChange={onChange} />);
    const select = screen.getByLabelText("Model");
    expect(select).toHaveValue("gemma_cloud");
    expect(screen.getByRole("option", { name: "Gemma 4 31B (Ollama Cloud) (default)" })).toBeInTheDocument();
    fireEvent.change(select, { target: { value: "qwen_local" } });
    expect(onChange).toHaveBeenCalledWith("qwen_local");
  });

  it("disables an unavailable model and says why", () => {
    render(<ModelPicker models={MODELS_ONE_UNAVAILABLE} value="gemma_cloud" onChange={() => {}} />);
    expect(screen.getByRole("option", { name: /Big hosted model \(unavailable: no tool calling\)/ })).toBeDisabled();
  });

  it("renders nothing for an empty list, and disables the select while busy", () => {
    const { container, rerender } = render(<ModelPicker models={[]} value={null} onChange={() => {}} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<ModelPicker models={MODELS} value="gemma_cloud" onChange={() => {}} disabled />);
    expect(screen.getByLabelText("Model")).toBeDisabled();
  });
});

describe("preselectModel", () => {
  it("takes the default when available", () => expect(preselectModel(MODELS)).toBe("gemma_cloud"));
  it("takes the first available model when the default is unavailable (D9)", () => {
    const models = [{ ...MODELS[0], available: false, unavailable_reason: "not_configured" as const }, MODELS[1]];
    expect(preselectModel(models)).toBe("qwen_local");
  });
  it("is null when nothing is available", () => {
    expect(preselectModel(MODELS.map((m) => ({ ...m, available: false })))).toBeNull();
  });
});

describe("useSandboxModels", () => {
  it("loads through the proxy and preselects", async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json(MODELS));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useSandboxModels());
    await waitFor(() => expect(result.current.status).toBe("ready"));
    expect(fetchMock.mock.calls[0][0]).toBe("/api/proxy/sandbox/models");
    expect(result.current.modelId).toBe("gemma_cloud");
  });

  it("falls back to no list on a refusal, so no model is sent", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ detail: {} }, { status: 403 })));
    const { result } = renderHook(() => useSandboxModels());
    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.models).toEqual([]);
    expect(result.current.modelId).toBeNull();
  });
});
