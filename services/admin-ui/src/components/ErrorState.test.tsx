import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));

import { ErrorState } from "./ErrorState";

afterEach(() => refresh.mockClear());

describe("ErrorState card variant", () => {
  it("renders an h3 title, the failed service, a status link and no reference ID", () => {
    render(<ErrorState variant="card" title="Couldn't load" description="Ingestion didn't answer." />);
    expect(screen.getByRole("heading", { level: 3, name: "Couldn't load" })).toBeInTheDocument();
    expect(screen.getByText("Ingestion didn't answer.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Check service status" })).toHaveAttribute("href", "/help");
    expect(screen.queryByText(/reference/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 1 })).not.toBeInTheDocument();
  });

  it("retries by refreshing the route's server data", () => {
    render(<ErrorState variant="card" title="Couldn't load" />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("leaves the page variant's h1 alone", () => {
    render(<ErrorState title="Couldn't load this page" reference="123" />);
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  });
});
