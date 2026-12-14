import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AgentRunner } from "./AgentRunner";
import { AGENT_EVENTS } from "./fixtures-agent";

vi.mock("react-force-graph-2d", () => ({ default: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

const sse = (events: typeof AGENT_EVENTS) => events.map((e) => `event: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`).join("");
const stream = (text: string) => new Response(new TextEncoder().encode(text), { status: 200, headers: { "content-type": "text/event-stream" } });
const NOT_VERIFIED = "The agent's own account; not verified";

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({ matches: true }) as unknown as typeof window.matchMedia;
});
afterEach(() => vi.restoreAllMocks());

async function run(goal = "Decide about this payment", input = "") {
  fireEvent.change(screen.getByLabelText("Goal"), { target: { value: goal } });
  if (input) fireEvent.change(screen.getByLabelText(/Input/), { target: { value: input } });
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  await screen.findByRole("heading", { name: "Report" });
}

describe("AgentRunner", () => {
  it("shows three example goals first, and an example fills the goal and input", () => {
    render(<AgentRunner />);
    const examples = within(screen.getByRole("list", { name: "" })).getAllByRole("button");
    expect(examples).toHaveLength(3);
    fireEvent.click(examples[2]);
    expect((screen.getByLabelText("Goal") as HTMLTextAreaElement).value).toContain("enhanced due diligence");
    expect((screen.getByLabelText(/Input/) as HTMLTextAreaElement).value).toContain('"amount_usd": 12500');
  });

  it("posts the goal and input, then shows the plan, steps, labels and footer", async () => {
    const fetchMock = vi.fn().mockResolvedValue(stream(sse(AGENT_EVENTS)));
    vi.stubGlobal("fetch", fetchMock);
    render(<AgentRunner />);
    await run("Decide", '{"a":1}');
    expect(fetchMock.mock.calls[0][0]).toBe("/api/proxy/sandbox/agent");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ goal: "Decide", input: '{"a":1}' });
    expect(screen.getByText("Revision 1")).toBeInTheDocument();
    expect(screen.getByText("No intent stated")).toBeInTheDocument();
    expect(screen.getByText("Dead end")).toBeInTheDocument();
    expect(screen.getByText("Repeat")).toBeInTheDocument();
    expect(screen.getByText("Over budget")).toBeInTheDocument();
    expect(screen.getAllByText(NOT_VERIFIED).length).toBeGreaterThan(2);
    expect(screen.getByTestId("agent-footer")).toHaveTextContent("4 of 12 steps");
    expect(screen.getByTestId("report-outcome")).toHaveTextContent("Partial");
    expect(screen.getByText(/tool-call budget was reached/)).toBeInTheDocument();
  });

  it("renders markup in the report and the input literally", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(stream(sse(AGENT_EVENTS))));
    const { container } = render(<AgentRunner />);
    await run("g", "<img src=x onerror=alert(1)>");
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(screen.getByText(/\$35 <b>flat<\/b>\./)).toBeInTheDocument();
  });

  it("a fragment chip highlights it in Sources, a node chip highlights it in Navigation", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(stream(sse(AGENT_EVENTS))));
    render(<AgentRunner />);
    await run();
    fireEvent.click(screen.getByRole("button", { name: "Show source F1" }));
    await waitFor(() => expect(document.getElementById("fragment-F1")).toHaveAttribute("data-highlighted", "true"));
    expect(screen.getAllByTestId("selection-reason").length).toBeGreaterThan(0);
    expect(screen.getByRole("tab", { name: "Sources" })).toHaveAttribute("data-state", "active");

    fireEvent.click(screen.getByRole("button", { name: "Show node N2" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: "Navigation" })).toHaveAttribute("data-state", "active"));
    expect(document.getElementById("node-N2")).toHaveAttribute("data-highlighted", "true");
    expect(document.getElementById("visit-4")).toHaveAttribute("data-highlighted", "true");
    expect(document.getElementById("visit-3")).not.toHaveAttribute("data-highlighted");
    expect(screen.getByRole("list", { name: "Visits in order" }).querySelectorAll("li")).toHaveLength(5);
  });

  it("lets the user pick which model call's context to read", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(stream(sse(AGENT_EVENTS))));
    render(<AgentRunner />);
    await run();
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Context window" }));
    expect(await screen.findByText(/900 tokens/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Model call"), { target: { value: "0" } });
    expect(await screen.findByText(/520 tokens/)).toBeInTheDocument();
  });

  it.each([
    [503, { detail: { code: "sandbox_unavailable", message: "x" } }, {}, /isn’t set up/],
    [429, { detail: { code: "sandbox_rate_limited", message: "x" } }, { "retry-after": "120" }, /Try again in 2 minutes/],
    [409, { detail: { code: "sandbox_busy", message: "x" } }, {}, /already in progress/],
    [500, { detail: { code: "x", message: "model exploded" } }, {}, /model exploded/],
  ])("shows the %i state", async (status, body, headers, text) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(body, { status, headers })));
    render(<AgentRunner />);
    fireEvent.change(screen.getByLabelText("Goal"), { target: { value: "g" } });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
  });

  it("says a stopped run was stopped, and keeps the steps so far", () => {
    render(<AgentRunner initialEvents={AGENT_EVENTS.slice(0, 5)} initialStatus="stopped" />);
    expect(screen.getByText(/Stopped by you after 1 step\./)).toBeInTheDocument();
    expect(screen.getByText("Step 1")).toBeInTheDocument();
  });

  it("explains a run that ended without a report", () => {
    const events = [...AGENT_EVENTS.slice(0, 3)];
    render(
      <AgentRunner
        initialEvents={[...events, { event: "report", data: { outcome: "cannot_complete", findings: [], gaps: [], next_actions: [], citations: [], unknown_citations: [], reason: "no report submitted", budget_reached: true } }]}
        initialStatus="done"
      />,
    );
    expect(screen.getByTestId("report-outcome")).toHaveTextContent("Cannot complete");
    expect(screen.getByText("openCG: no report submitted.")).toBeInTheDocument();
  });
});
