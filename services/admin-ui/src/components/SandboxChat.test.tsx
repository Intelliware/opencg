import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EVENTS, MODELS } from "./fixtures-sandbox";
import { SandboxChat } from "./SandboxChat";
import { sentBody, stubFetch } from "./test-fetch";

vi.mock("react-force-graph-2d", () => ({ default: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

const sse = (events: typeof EVENTS) => events.map((e) => `event: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`).join("");

function stream(text: string, init: ResponseInit = {}) {
  return new Response(new TextEncoder().encode(text), { status: 200, headers: { "content-type": "text/event-stream" }, ...init });
}

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({ matches: true }) as unknown as typeof window.matchMedia;
});
afterEach(() => vi.restoreAllMocks());

async function ask(question: string) {
  fireEvent.change(screen.getByLabelText("Your question"), { target: { value: question } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
}

describe("SandboxChat", () => {
  it("shows three example questions first", () => {
    render(<SandboxChat />);
    expect(within(screen.getByRole("region", { name: "Conversation" })).getAllByRole("listitem")).toHaveLength(3);
  });

  it("renders markup in an answer literally, with citation chips for known labels only", async () => {
    stubFetch(stream(sse(EVENTS)));
    render(<SandboxChat />);
    await ask("How does onboarding work?");
    const text = await screen.findByTestId("answer-text");
    expect(text.textContent).toContain("<b>Bold</b> is not markup here.");
    expect(text.querySelector("b")).toBeNull();
    expect(text.querySelector("a")).toBeNull();
    expect(screen.getByRole("button", { name: "Show source F1" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show source F9" })).toBeNull();
    expect(screen.getByText("F9?")).toBeInTheDocument();
  });

  it("a chip opens the Sources tab with the fragment highlighted", async () => {
    stubFetch(stream(sse(EVENTS)));
    render(<SandboxChat />);
    await ask("How does onboarding work?");
    fireEvent.click(await screen.findByRole("button", { name: "Show source F1" }));
    await waitFor(() => expect(document.getElementById("fragment-F1")).toHaveAttribute("data-highlighted", "true"));
    expect(screen.getByRole("link", { name: "Open audit record" })).toHaveAttribute("href", "/queries/42");
  });

  it("links the not-configured state to the help page", async () => {
    stubFetch(Response.json({ detail: { code: "sandbox_unavailable", message: "x" } }, { status: 503 }));
    render(<SandboxChat />);
    await ask("hello");
    expect(await screen.findByRole("link", { name: /help/i })).toHaveAttribute("href", "/help");
  });

  it("labels the model's reasoning as its own, unverified account", async () => {
    const withReasoning = EVENTS.map((e) =>
      e.event === "model_turn" && e.data.turn === 1 ? { ...e, data: { ...e.data, reasoning: "I should search." } } : e,
    ) as typeof EVENTS;
    stubFetch(stream(sse(withReasoning)));
    render(<SandboxChat />);
    await ask("How does onboarding work?");
    expect(await screen.findByText("The model’s own account; not verified")).toBeInTheDocument();
    expect(screen.queryByText(/own reasoning/)).toBeNull();
  });

  it.each([
    [503, { detail: { code: "sandbox_unavailable", message: "x" } }, /isn’t set up/],
    [429, { detail: { code: "sandbox_rate_limited", message: "x" } }, /hourly limit/],
    [409, { detail: { code: "sandbox_busy", message: "x" } }, /already running/],
    [403, { detail: { message: "Not entitled to sandbox.chat." } }, /Not entitled to sandbox\.chat\./],
    [401, { message: "Sign in again." }, /Sign in again\./],
    [503, { detail: { code: "sandbox_limiter_unavailable", message: "Rate limiter is unavailable." } }, /Rate limiter is unavailable\./],
  ])("shows the state for a %s answer", async (status, body, expected) => {
    stubFetch(Response.json(body, { status, headers: { "retry-after": "90" } }));
    render(<SandboxChat />);
    await ask("hello");
    expect(await screen.findByRole("alert")).toHaveTextContent(expected);
  });

  it("shows a reason under each source and the funnel at the top of the context window", async () => {
    stubFetch(stream(sse(EVENTS)));
    render(<SandboxChat />);
    await ask("How does onboarding work?");
    fireEvent.click(await screen.findByRole("button", { name: "Show source F1" }));
    expect(await screen.findByTestId("selection-reason")).toHaveTextContent("2nd by meaning (0.81), 1st by keywords");
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Context window" }));
    expect(await screen.findByRole("heading", { name: "How this context was built" })).toBeInTheDocument();
  });

  it("highlights a concept's fragments, and a fragment's concepts", async () => {
    stubFetch(stream(sse(EVENTS)));
    render(<SandboxChat />);
    await ask("How does onboarding work?");
    await screen.findByTestId("answer-text");
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Graph" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Buddy programme/ }));
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Sources" }));
    await waitFor(() => expect(document.getElementById("fragment-F1")).toHaveAttribute("data-highlighted", "true"));

    fireEvent.click(screen.getByRole("button", { name: "Show in graph: F1" }));
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Graph" }));
    expect((await screen.findByRole("button", { name: /^Buddy programme/ })).closest("li")).toHaveAttribute("data-highlighted", "true");
    expect(screen.getByRole("button", { name: /^Laptop policy/ }).closest("li")).not.toHaveAttribute("data-highlighted");
  });
  it("sends the chosen model with each question and labels the answer with it", async () => {
    const withLabel = EVENTS.map((e) => (e.event === "start" ? { ...e, data: { ...e.data, id: "qwen_local", label: MODELS[1].label } } : e));
    const fetchMock = stubFetch(stream(sse(withLabel)));
    render(<SandboxChat />);
    const select = await screen.findByLabelText("Model");
    expect(select).toHaveValue("gemma_cloud");
    fireEvent.change(select, { target: { value: "qwen_local" } });
    await ask("How does onboarding work?");
    await screen.findByTestId("answer-text");
    expect(sentBody(fetchMock).model).toBe("qwen_local");
    expect(screen.getByText(MODELS[1].label, { selector: "span" })).toBeInTheDocument();
  });

  it("sends no model when the list is empty", async () => {
    const fetchMock = stubFetch(stream(sse(EVENTS)), []);
    render(<SandboxChat />);
    await ask("How does onboarding work?");
    await screen.findByTestId("answer-text");
    expect(screen.queryByLabelText("Model")).toBeNull();
    expect(sentBody(fetchMock)).not.toHaveProperty("model");
  });
});
