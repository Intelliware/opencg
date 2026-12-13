import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RunNowPanel } from "./RunNowPanel";

const refresh = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh }),
}));

afterEach(() => {
  vi.restoreAllMocks();
  refresh.mockReset();
});

describe("RunNowPanel", () => {
  it("rejects a blank repository URL without calling fetch", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<RunNowPanel />);
    fireEvent.change(screen.getByPlaceholderText("https://github.com/owner/repo"), {
      target: { value: "   " },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Run now" }).closest("form")!);

    expect(await screen.findByText("Enter a repository URL.")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("shows the server's reason when the URL is rejected", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ error: "scheme 'http' is not allowed" }), { status: 422 }),
    );
    render(<RunNowPanel />);
    fireEvent.change(screen.getByPlaceholderText("https://github.com/owner/repo"), {
      target: { value: "http://example.com/repo.git" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));

    expect(await screen.findByText("scheme 'http' is not allowed")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("accepts scp-style and local paths (validated server-side)", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    render(<RunNowPanel />);
    fireEvent.change(screen.getByPlaceholderText("https://github.com/owner/repo"), {
      target: { value: "git@github.com:example/repo.git" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("submits a valid repository URL and refreshes", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    render(<RunNowPanel />);
    fireEvent.change(screen.getByPlaceholderText("https://github.com/owner/repo"), {
      target: { value: "https://github.com/example/repo" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));

    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "/api/proxy/ingestion/git/run",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ repo_url: "https://github.com/example/repo" }),
      }),
    );
  });
});

describe("RunNowPanel as the palette's landing point", () => {
  afterEach(() => {
    window.history.replaceState(null, "", "/");
  });

  it("focuses the repository field when it mounts with #run-now", () => {
    window.history.replaceState(null, "", "/ingestion#run-now");
    render(<RunNowPanel />);
    expect(document.activeElement).toBe(screen.getByLabelText("Repository URL"));
  });

  it("leaves focus alone on an ordinary visit", () => {
    window.history.replaceState(null, "", "/ingestion");
    render(<RunNowPanel />);
    expect(document.activeElement).not.toBe(screen.getByLabelText("Repository URL"));
  });

  it("carries the ids the palette and links aim at", () => {
    render(<RunNowPanel />);
    expect(screen.getByLabelText("Repository URL")).toHaveAttribute("id", "run-now-repo-url");
    expect(document.getElementById("run-now")).toContainElement(screen.getByLabelText("Repository URL"));
  });
});
