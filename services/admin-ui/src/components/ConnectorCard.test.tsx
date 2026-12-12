import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConnectorCard } from "./ConnectorCard";

describe("ConnectorCard", () => {
  it("renders a supported connector and last-run summary", () => {
    render(
      <ConnectorCard
        connector={{ name: "git", supported: true }}
        lastRunSummary="succeeded · 12 files"
      />,
    );
    expect(screen.getByText("git")).toBeInTheDocument();
    expect(screen.getByText("supported")).toBeInTheDocument();
    expect(screen.getByText(/12 files/)).toBeInTheDocument();
  });

  it("renders a deferred connector reason", () => {
    render(
      <ConnectorCard
        connector={{
          name: "confluence",
          supported: false,
          reason: "deferred: add-confluence-connector",
        }}
      />,
    );
    expect(screen.getByText("deferred")).toBeInTheDocument();
    expect(screen.getByText(/add-confluence-connector/)).toBeInTheDocument();
  });

  it("lists sources with their status and next run", () => {
    render(
      <ConnectorCard
        connector={{
          name: "git",
          supported: true,
          sources: [
            {
              name: "handbook",
              classification: "internal",
              every_minutes: 60,
              status: "scheduled",
              last_run_at: "2026-12-10T12:00:00Z",
              last_status: "succeeded",
              next_run_at: "2026-12-10T13:00:00Z",
              error_count: 0,
            },
          ],
        }}
      />,
    );
    expect(screen.getByText("handbook")).toBeInTheDocument();
    expect(screen.getByText("scheduled")).toBeInTheDocument();
    expect(screen.getByText(/next:/)).toHaveTextContent(
      new Date("2026-12-10T13:00:00Z").toLocaleString(),
    );
    expect(screen.queryByText(/error/)).not.toBeInTheDocument();
  });

  it("shows a failing source's error count with the last error as a tooltip", () => {
    render(
      <ConnectorCard
        connector={{
          name: "git",
          supported: true,
          sources: [
            {
              name: "handbook",
              classification: "internal",
              status: "failed",
              last_status: "failed",
              last_error: "clone of <options.repo_url> failed",
              error_count: 3,
            },
          ],
        }}
      />,
    );
    expect(screen.getByText("failed", { selector: "div,span" })).toBeInTheDocument();
    expect(screen.getByText("3 errors")).toHaveAttribute(
      "title",
      "clone of <options.repo_url> failed",
    );
  });

  it("renders as before when a connector has no sources", () => {
    render(<ConnectorCard connector={{ name: "git", supported: true, sources: [] }} />);
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });
});

