import { useEffect, useRef, useState } from "react";
import { ApiError, analyzeRepository, getCapabilities, getHealth, isValidGitHubRepositoryUrl } from "./api/client";
import DependencyPage from "./components/DependencyPage";
import FileExplorerPage from "./components/FileExplorerPage";
import Header, { type ConnectionState } from "./components/Header";
import OverviewPage from "./components/OverviewPage";
import RepositorySubmit from "./components/RepositorySubmit";
import Sidebar, { type NavigationPage } from "./components/Sidebar";
import type { CapabilitiesResponse, UnifiedAnalysisResult } from "./types/api";

interface ErrorState {
  code: string;
  title: string;
  message: string;
}

function friendlyError(error: unknown): ErrorState {
  if (error instanceof ApiError) {
    const messages: Record<string, [string, string]> = {
      INVALID_REPOSITORY_URL: ["Invalid repository URL", "Use a public HTTPS GitHub URL in the form github.com/owner/repository."],
      PRIVATE_REPOSITORY: ["Private repository", "CodeLens currently supports public GitHub repositories only."],
      REPOSITORY_NOT_FOUND: ["Repository not found", "Check the owner and repository name. The repository may be private or deleted."],
      GITHUB_RATE_LIMIT: ["GitHub API rate limit", "GitHub has temporarily limited requests. Wait briefly, then try again."],
      RATE_LIMITED: ["Too many requests", "This API instance is busy. Wait briefly and retry."],
      REPOSITORY_LIMIT_EXCEEDED: ["Repository too large", "The repository exceeds the configured file or download limits."],
      ANALYSIS_TIMEOUT: ["Analysis timed out", "The repository took too long to analyze. Try a smaller repository."],
      ANALYSIS_BUSY: ["Server busy", "Another analysis is running. Wait for it to finish and retry."],
      NO_PYTHON_FILES: ["No supported Python files", "This repository does not contain Python files within the supported retrieval limits."],
      EMPTY_REPOSITORY: ["No supported files", "The repository snapshot contains no supported retrievable files."],
      GITHUB_NETWORK_ERROR: ["Backend connection problem", "The backend could not reach GitHub. Check network availability and retry."],
      BACKEND_UNAVAILABLE: ["Backend unavailable", "The API is offline or still starting. Retry in a moment."],
    };
    const [title, fallback] = messages[error.code] ?? ["Analysis failed", "The request could not be completed. Try again."];
    return { code: error.code, title, message: error.message || fallback };
  }
  if (error instanceof DOMException && error.name === "AbortError") {
    return { code: "CANCELLED", title: "Request cancelled", message: "The previous analysis was cancelled." };
  }
  return { code: "UNEXPECTED_ERROR", title: "Unexpected error", message: "Something went wrong while preparing or analyzing the repository." };
}

export default function App() {
  const [connectionState, setConnectionState] = useState<ConnectionState>("checking");
  const [capabilities, setCapabilities] = useState<CapabilitiesResponse | null>(null);
  const [activePage, setActivePage] = useState<NavigationPage>("overview");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [loading, setLoading] = useState(false);
  const [coldStartHint, setColdStartHint] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [errorState, setErrorState] = useState<ErrorState | null>(null);
  const [result, setResult] = useState<UnifiedAnalysisResult | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const coldStartTimer = useRef<number | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([getHealth(controller.signal), getCapabilities(controller.signal)])
      .then(([, capabilitiesResult]) => {
        setConnectionState("connected");
        setCapabilities(capabilitiesResult);
      })
      .catch((error) => {
        if (!(error instanceof DOMException && error.name === "AbortError")) setConnectionState("disconnected");
      });
    return () => controller.abort();
  }, []);

  useEffect(() => () => {
    abortRef.current?.abort();
    if (coldStartTimer.current) window.clearTimeout(coldStartTimer.current);
  }, []);

  async function runAnalysis(url: string) {
    if (loading) return;
    setValidationError(null);
    setErrorState(null);
    if (!isValidGitHubRepositoryUrl(url)) {
      setValidationError("Enter a valid public GitHub URL, for example https://github.com/owner/repository.");
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setColdStartHint(false);
    coldStartTimer.current = window.setTimeout(() => setColdStartHint(true), 2500);

    try {
      const analysis = await analyzeRepository(url, controller.signal);
      setResult(analysis);
      setConnectionState("connected");
      setActivePage("overview");
    } catch (error) {
      setErrorState(friendlyError(error));
      if (error instanceof ApiError && error.code === "BACKEND_UNAVAILABLE") setConnectionState("disconnected");
    } finally {
      if (coldStartTimer.current) window.clearTimeout(coldStartTimer.current);
      setColdStartHint(false);
      setLoading(false);
    }
  }

  function exportJson() {
    if (!result) return;
    const blob = new Blob([JSON.stringify(result, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `codelens-${result.repository_owner}-${result.repository_name}-${result.commit_sha.slice(0, 12)}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="app-shell">
      <Sidebar collapsed={sidebarCollapsed} activePage={activePage} onToggle={() => setSidebarCollapsed((value) => !value)} onNavigate={setActivePage} />
      {sidebarCollapsed && <button type="button" className="mobile-overlay" aria-label="Close navigation" onClick={() => setSidebarCollapsed(false)} />}
      <main className="main-shell">
        <Header connectionState={connectionState} repositoryName={result ? `${result.repository_owner}/${result.repository_name}` : undefined} onMenu={() => setSidebarCollapsed((value) => !value)} />
        <div className="content-shell">
          <RepositorySubmit
            capabilities={capabilities}
            loading={loading}
            onSubmit={runAnalysis}
            onExample={runAnalysis}
            validationError={validationError}
            coldStartHint={coldStartHint}
          />

          {loading && (
            <section className="loading-panel" role="status" aria-live="polite">
              <div className="loading-spinner" aria-hidden="true" />
              <div><h2>Analyzing repository</h2><p>Retrieving the pinned commit and running static analysis.</p></div>
            </section>
          )}

          {!loading && errorState && (
            <section className="error-panel" role="alert">
              <div className="error-icon" aria-hidden="true">!</div>
              <div>
                <p className="section-kicker">{errorState.code}</p>
                <h2>{errorState.title}</h2>
                <p>{errorState.message}</p>
              </div>
              <button type="button" className="secondary-button" onClick={() => setErrorState(null)}>Dismiss</button>
            </section>
          )}

          {!loading && !errorState && result && activePage === "overview" && (
            <OverviewPage result={result} onExport={exportJson} />
          )}
          {!loading && !errorState && result && activePage === "files" && (
            <FileExplorerPage files={result.file_analyses} repositoryOwner={result.repository_owner} repositoryName={result.repository_name} commitSha={result.commit_sha} />
          )}
          {!loading && !errorState && result && activePage === "dependencies" && (
            <DependencyPage result={result} />
          )}
          {!loading && !errorState && !result && (
            <section className="landing-panel">
              <p className="section-kicker">Static repository workspace</p>
              <h2>Understand a codebase before changing it.</h2>
              <p>Submit a public GitHub repository to inspect Python structure, imports, entry points, and dependency relationships.</p>
              <div className="landing-traits">
                <span>AST analysis</span><span>Dependency metrics</span><span>Commit-pinned results</span>
              </div>
            </section>
          )}
        </div>
      </main>
    </div>
  );
}
