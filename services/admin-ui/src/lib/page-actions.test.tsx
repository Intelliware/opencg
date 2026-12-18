import { render } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const toast = vi.hoisted(() => ({ message: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const { dispatchPageAction, runPageAction, usePageAction } = await import("./page-actions");

function Probe({ handler }: { handler: (() => void) | null }) {
  usePageAction("probe", handler);
  return null;
}

beforeEach(() => toast.message.mockReset());

describe("page actions", () => {
  it("runs the registered handler, and the latest one after a rerender", () => {
    const first = vi.fn();
    const second = vi.fn();
    const view = render(<Probe handler={first} />);
    view.rerender(<Probe handler={second} />);
    dispatchPageAction("probe");
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledOnce();
  });

  it("forgets the handler on unmount and when it is null", () => {
    const view = render(<Probe handler={vi.fn()} />);
    view.rerender(<Probe handler={null} />);
    expect(runPageAction("probe")).toBe(false);
    view.rerender(<Probe handler={vi.fn()} />);
    view.unmount();
    dispatchPageAction("probe");
    expect(toast.message).toHaveBeenCalledWith("That action isn't available here right now.");
  });
});
