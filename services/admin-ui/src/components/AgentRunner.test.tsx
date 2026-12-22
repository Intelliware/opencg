import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AgentRunner } from "./AgentRunner";
import { AGENT_EVENTS } from "./fixtures-agent";
import { MODELS } from "./fixtures-sandbox";
import { nonModelCalls, sentBody, stubFetch } from "./test-fetch";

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
  await screen.findByRole("heading", { name: "Orchestration plan" });
}

const exampleButtons = () => within(screen.getByText("Example goals").parentElement as HTMLElement).getAllByRole("button");

describe("AgentRunner", () => {
  it("says it simulates an orchestrator", () => {
    render(<AgentRunner />);
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("This simulates an orchestrator agent.");
    expect(note).toHaveTextContent("openCG lookups run for real");
    expect(note).toHaveTextContent("never executed");
  });

  it("shows three example goals first, and an example fills the goal and input", () => {
    render(<AgentRunner />);
    const examples = exampleButtons();
    expect(examples).toHaveLength(3);
    fireEvent.click(examples[2]);
    expect((screen.getByLabelText("Goal") as HTMLTextAreaElement).value).toContain("$250,000");
    expect((screen.getByLabelText(/Input/) as HTMLTextAreaElement).value).toContain('"amount_usd": 250000');
  });

  it("edits the downstream agents and sends the edited list", async () => {
    const fetchMock = stubFetch(stream(sse(AGENT_EVENTS)));
    render(<AgentRunner />);
    expect(screen.getByLabelText("Agent 1 name")).toHaveValue("payments-agent");
    fireEvent.click(screen.getByRole("button", { name: /^Remove agent 2, notify-agent/ }));
    fireEvent.click(screen.getByRole("button", { name: "Add agent" }));
    fireEvent.change(screen.getByLabelText("Agent 3 name"), { target: { value: "kyc-agent" } });
    fireEvent.change(screen.getByLabelText("Agent 3 description"), { target: { value: "Can run KYC checks." } });
    await run("Decide");
    expect(sentBody(fetchMock).agents).toEqual([
      { name: "payments-agent", description: "Can hold, release or flag payments." },
      { name: "case-agent", description: "Can open and update cases." },
      { name: "kyc-agent", description: "Can run KYC checks." },
    ]);
  });

  it("stops offering to add agents at 20", () => {
    render(<AgentRunner />);
    for (let i = 0; i < 17; i++) fireEvent.click(screen.getByRole("button", { name: "Add agent" }));
    expect(screen.getByRole("button", { name: "Add agent" })).toBeDisabled();
    expect(screen.getByText("At most 20 agents.")).toBeInTheDocument();
  });

  it("posts the goal and input, then shows the plan, steps, labels and footer", async () => {
    const fetchMock = stubFetch(stream(sse(AGENT_EVENTS)));
    render(<AgentRunner />);
    await run("Decide", '{"a":1}');
    expect(nonModelCalls(fetchMock)[0][0]).toBe("/api/proxy/sandbox/agent");
    const sent = sentBody(fetchMock);
    expect(sent).toMatchObject({ goal: "Decide", input: '{"a":1}' });
    expect(sent.agents).toHaveLength(3);
    expect(screen.getByRole("heading", { name: "Orchestration plan" })).toBeInTheDocument();
    expect(screen.getAllByText(NOT_VERIFIED).length).toBeGreaterThan(0);
    expect(screen.getByTestId("agent-footer")).toHaveTextContent("7 of 12 steps");
    expect(screen.getByTestId("report-outcome")).toHaveTextContent("Partial");
    expect(screen.getByText(/tool-call budget was reached/)).toBeInTheDocument();
  });

  it("lists the work items with their agent, action, context and dependencies", async () => {
    stubFetch(stream(sse(AGENT_EVENTS)));
    render(<AgentRunner />);
    await run();
    const items = within(screen.getByRole("list", { name: "Work items" })).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("W1");
    expect(items[0]).toHaveTextContent("payments-agent");
    expect(items[0]).toHaveTextContent("hold_payment");
    expect(items[0]).toHaveTextContent("amount_usd: 250000");
    expect(items[1]).toHaveTextContent("Depends on W1");
    expect(within(items[0]).getByRole("button", { name: "Show source F4" })).toBeInTheDocument();
    expect(within(items[2]).getByRole("button", { name: "Show node N1" })).toBeInTheDocument();
  });

  it("marks simulated steps as not executed, and real reads as openCG lookups", async () => {
    stubFetch(stream(sse(AGENT_EVENTS)));
    render(<AgentRunner />);
    await run();
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Plan and steps" }));
    const simulated = await screen.findAllByText("Simulated, not executed");
    expect(simulated).toHaveLength(2);
    const step6 = document.getElementById("step-6") as HTMLElement;
    expect(step6).toHaveAttribute("data-simulated", "true");
    expect(step6).toHaveTextContent("payments-agent");
    expect(step6).toHaveTextContent("hold_payment");
    expect(document.getElementById("step-1")).not.toHaveAttribute("data-simulated");
    expect(within(document.getElementById("step-1") as HTMLElement).getByText("openCG lookup")).toBeInTheDocument();
    expect(screen.getByText("Revision 1")).toBeInTheDocument();
    expect(screen.getByText("No intent stated")).toBeInTheDocument();
    expect(screen.getByText("Dead end")).toBeInTheDocument();
    expect(screen.getByText("Repeat")).toBeInTheDocument();
    expect(screen.getByText("Over budget")).toBeInTheDocument();
  });

  it("opens on Context gathered, with reasons, what relies on each piece, and the unused context", async () => {
    stubFetch(stream(sse(AGENT_EVENTS)));
    render(<AgentRunner />);
    await run();
    expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual(["Context gathered", "Plan and steps", "Navigation", "Context window"]);
    expect(screen.getByRole("tab", { name: "Context gathered" })).toHaveAttribute("data-state", "active");
    expect(screen.getAllByText("Computed by openCG").length).toBeGreaterThan(0);
    const step1 = within(screen.getByRole("region", { name: "Context from step 1" }));
    expect(step1.getAllByTestId("selection-reason")).toHaveLength(3);
    expect(document.getElementById("fragment-F1")).toHaveTextContent("Relied on by: Work items W1; Finding 1");
    expect(document.getElementById("fragment-F3")).toHaveTextContent("Not used in the plan");
    expect(document.getElementById("fragment-F1")).not.toHaveTextContent("Not used in the plan");
    expect(document.getElementById("gathered-node-N2")).toHaveTextContent("Work items W1, W3");
    expect(screen.getAllByText("Not used in the plan").length).toBeGreaterThanOrEqual(2); // badge and line, F3 only
    expect(document.getElementById("fragment-F1")?.parentElement?.closest("section")).toHaveAccessibleName("Context from step 1");
  });

  it("renders markup in the report and the input literally", async () => {
    stubFetch(stream(sse(AGENT_EVENTS)));
    const { container } = render(<AgentRunner />);
    await run("g", "<img src=x onerror=alert(1)>");
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(screen.getByText(/\$35 <b>flat<\/b>\./)).toBeInTheDocument();
  });

  it("a fragment chip highlights it in Context gathered, a node chip highlights it in Navigation", async () => {
    stubFetch(stream(sse(AGENT_EVENTS)));
    render(<AgentRunner />);
    await run();
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Plan and steps" }));
    fireEvent.click(screen.getAllByRole("button", { name: "Show source F4" })[0]);
    await waitFor(() => expect(document.getElementById("fragment-F4")).toHaveAttribute("data-highlighted", "true"));
    expect(screen.getByRole("tab", { name: "Context gathered" })).toHaveAttribute("data-state", "active");

    fireEvent.click(screen.getAllByRole("button", { name: "Show node N2" })[0]);
    await waitFor(() => expect(screen.getByRole("tab", { name: "Navigation" })).toHaveAttribute("data-state", "active"));
    expect(document.getElementById("node-N2")).toHaveAttribute("data-highlighted", "true");
    expect(document.getElementById("visit-5")).toHaveAttribute("data-highlighted", "true");
    expect(document.getElementById("visit-4")).not.toHaveAttribute("data-highlighted");
    expect(screen.getByRole("list", { name: "Visits in order" }).querySelectorAll("li")).toHaveLength(7);
  });

  it("lets the user pick which model call's context to read", async () => {
    stubFetch(stream(sse(AGENT_EVENTS)));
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
    stubFetch(Response.json(body, { status, headers }));
    render(<AgentRunner />);
    fireEvent.change(screen.getByLabelText("Goal"), { target: { value: "g" } });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
  });

  it("says a stopped run was stopped, and keeps the steps so far", () => {
    render(<AgentRunner initialEvents={AGENT_EVENTS.slice(0, 5)} initialStatus="stopped" />);
    expect(screen.getByText(/Stopped by you after 1 step\./)).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Plan and steps" }));
    expect(screen.getByText("Step 1")).toBeInTheDocument();
  });

  it("explains a run that ended without a plan", () => {
    render(
      <AgentRunner
        initialEvents={[...AGENT_EVENTS.slice(0, 3), { event: "report", data: { outcome: "cannot_complete", findings: [], gaps: [], next_actions: [], citations: [], unknown_citations: [], reason: "no report submitted", budget_reached: true } }]}
        initialStatus="done"
      />,
    );
    expect(screen.getByTestId("report-outcome")).toHaveTextContent("Cannot complete");
    expect(screen.getByText("openCG: no report submitted.")).toBeInTheDocument();
    expect(screen.getByText("No work items were planned.")).toBeInTheDocument();
  });
  it("offers the tenant's models, sends the chosen one and shows its label on the report", async () => {
    const fetchMock = stubFetch(stream(sse(AGENT_EVENTS.map((e) => (e.event === "start" ? { ...e, data: { ...e.data, id: "qwen_local", label: MODELS[1].label } } : e)))));
    render(<AgentRunner />);
    const select = await screen.findByLabelText("Model");
    expect(select).toHaveValue("gemma_cloud");
    fireEvent.change(select, { target: { value: "qwen_local" } });
    await run("Decide");
    expect(sentBody(fetchMock).model).toBe("qwen_local");
    expect(screen.getByTestId("report-model")).toHaveTextContent(`Model: ${MODELS[1].label}`);
  });

  it("sends no model when the list could not be loaded", async () => {
    const fetchMock = stubFetch(stream(sse(AGENT_EVENTS)), []);
    render(<AgentRunner />);
    await run("Decide");
    expect(screen.queryByLabelText("Model")).toBeNull();
    expect(sentBody(fetchMock)).not.toHaveProperty("model");
  });
});
