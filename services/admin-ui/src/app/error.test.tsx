import { act, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));

import RouteError from "./error";

afterEach(() => {
  vi.restoreAllMocks();
  refresh.mockClear();
});

const boom = (digest?: string) => Object.assign(new Error("boom"), digest ? { digest } : {});

describe("the error boundary", () => {
  it("quotes the server's digest", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(<RouteError error={boom("2614399412")} reset={() => {}} />);
    expect(screen.getByRole("heading", { level: 1, name: "Couldn't load this page" })).toBeInTheDocument();
    expect(screen.getByText("2614399412")).toBeInTheDocument();
  });

  it("generates nothing random while rendering, so server and client renders match", () => {
    const uuid = vi.spyOn(crypto, "randomUUID");
    const first = renderToString(<RouteError error={boom()} reset={() => {}} />);
    const second = renderToString(<RouteError error={boom()} reset={() => {}} />);
    expect(uuid).not.toHaveBeenCalled();
    expect(first).toBe(second);
  });

  it("generates an ID after render without a digest, and logs it with the error", async () => {
    vi.spyOn(crypto, "randomUUID").mockReturnValue("abcdef12-0000-4000-8000-000000000000");
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const error = boom();
    await act(async () => {
      render(<RouteError error={error} reset={() => {}} />);
    });
    expect(screen.getByText("abcdef12")).toBeInTheDocument();
    expect(log).toHaveBeenCalledWith("[opencg/admin-ui] error abcdef12", error);
  });

  it("retries by fetching the route again, not only re-rendering", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const reset = vi.fn();
    render(<RouteError error={boom("d1")} reset={reset} />);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Retry" })));
    expect(refresh).toHaveBeenCalledOnce();
    expect(reset).toHaveBeenCalledOnce();
  });

  it("links to the service status page inside the app", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(<RouteError error={boom("d1")} reset={() => {}} />);
    expect(screen.getByRole("link", { name: "Check service status" })).toHaveAttribute("href", "/help");
  });
});
