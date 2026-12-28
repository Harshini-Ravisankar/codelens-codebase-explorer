import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { analysisFixture, capabilitiesFixture } from "./fixtures";

function mockFetch({
  analyze,
}: {
  analyze?: (init?: RequestInit) => Promise<Response>;
} = {}) {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/api/health")) {
      return new Response(JSON.stringify({ status: "ok" }), { status: 200, headers: { "Content-Type": "application/json" } });
    }
    if (url.endsWith("/api/capabilities")) {
      return new Response(JSON.stringify(capabilitiesFixture), { status: 200, headers: { "Content-Type": "application/json" } });
    }
    if (url.endsWith("/api/analyze") && analyze) {
      return analyze(init);
    }
    throw new Error(`Unexpected request: ${url}`);
  }));
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("CodeLens dashboard", () => {
  it("validates repository URL submission", async () => {
    mockFetch();
    render(<App />);

    await waitFor(() => expect(screen.getByText("Backend connected")).toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "Analyze repository" }));
    expect(await screen.findByText(/valid public GitHub URL/i)).toBeInTheDocument();
  });

  it("shows loading state and renders a successful analysis", async () => {
    let resolveAnalyze!: (response: Response) => void;
    mockFetch({
      analyze: () => new Promise<Response>((resolve) => { resolveAnalyze = resolve; }),
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend connected")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("GitHub repository URL"), {
      target: { value: "https://github.com/octocat/Hello-World" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Analyze repository" }));

    expect(await screen.findByText("Analyzing repository")).toBeInTheDocument();
    resolveAnalyze(new Response(JSON.stringify(analysisFixture), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }));
    expect((await screen.findAllByText("octocat/Hello-World")).length).toBeGreaterThan(0);
    expect(screen.getByText(/Partial analysis:/i)).toBeTruthy();
  });

  it("shows backend error states with recovery", async () => {
    mockFetch({
      analyze: async () => new Response(JSON.stringify({
        error: { code: "REPOSITORY_NOT_FOUND", message: "The repository was not found or is not publicly accessible." },
      }), { status: 404, headers: { "Content-Type": "application/json" } }),
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend connected")).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("GitHub repository URL"), {
      target: { value: "https://github.com/octocat/Missing" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Analyze repository" }));

    expect(await screen.findByText("Repository not found")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("Repository not found")).not.toBeInTheDocument();
  });

  it("supports file search and file selection", async () => {
    mockFetch({
      analyze: async () => new Response(JSON.stringify(analysisFixture), { status: 200, headers: { "Content-Type": "application/json" } }),
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend connected")).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("GitHub repository URL"), {
      target: { value: "https://github.com/octocat/Hello-World" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Analyze repository" }));
    await screen.findAllByText("octocat/Hello-World");

    await userEvent.click(screen.getByRole("button", { name: "File Explorer" }));
    expect(screen.getByRole("heading", { name: "src/main.py" })).toBeInTheDocument();

    const search = screen.getByRole("searchbox", { name: "Search file paths" });
    await userEvent.type(search, "broken");
    expect(screen.getAllByText("broken.py").length).toBeGreaterThan(0);
  });

  it("navigates to dependency insights", async () => {
    mockFetch({
      analyze: async () => new Response(JSON.stringify(analysisFixture), { status: 200, headers: { "Content-Type": "application/json" } }),
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend connected")).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("GitHub repository URL"), {
      target: { value: "https://github.com/octocat/Hello-World" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Analyze repository" }));
    await screen.findAllByText("octocat/Hello-World");

    await userEvent.click(screen.getByRole("button", { name: "Dependencies" }));
    expect(screen.getByRole("heading", { name: "Dependency insights" })).toBeInTheDocument();
  });

  it("prevents duplicate submissions while loading", async () => {
    let resolveAnalyze!: (response: Response) => void;
    mockFetch({
      analyze: () => new Promise<Response>((resolve) => { resolveAnalyze = resolve; }),
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend connected")).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("GitHub repository URL"), {
      target: { value: "https://github.com/octocat/Hello-World" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Analyze repository" }));

    expect(screen.getByRole("button", { name: "Analyzing…" })).toBeDisabled();
    resolveAnalyze(new Response(JSON.stringify(analysisFixture), { status: 200, headers: { "Content-Type": "application/json" } }));
  });

  it("exports the complete analysis as a JSON download", async () => {
    const createObjectURL = vi.fn(() => "blob:test");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", { value: createObjectURL, configurable: true });
    Object.defineProperty(URL, "revokeObjectURL", { value: revokeObjectURL, configurable: true });
    mockFetch({
      analyze: async () => new Response(JSON.stringify(analysisFixture), { status: 200, headers: { "Content-Type": "application/json" } }),
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend connected")).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("GitHub repository URL"), {
      target: { value: "https://github.com/octocat/Hello-World" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Analyze repository" }));
    await screen.findAllByText("octocat/Hello-World");

    await userEvent.click(screen.getByRole("button", { name: "Export JSON" }));
    expect(createObjectURL).toHaveBeenCalled();
    expect(revokeObjectURL).toHaveBeenCalled();
  });
});
