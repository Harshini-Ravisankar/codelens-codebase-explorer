import { useEffect, useState } from "react";

type ConnectionState = "checking" | "connected" | "disconnected";

interface HealthResponse {
  status: string;
}

const apiBaseUrl = (
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000"
).replace(/\/+$/, "");

function App() {
  const [connectionState, setConnectionState] =
    useState<ConnectionState>("checking");

  useEffect(() => {
    const controller = new AbortController();

    async function checkBackendHealth() {
      try {
        const response = await fetch(`${apiBaseUrl}/api/health`, {
          signal: controller.signal,
        });

        if (!response.ok) {
          throw new Error(`Backend returned HTTP ${response.status}`);
        }

        const health: HealthResponse = await response.json();
        setConnectionState(
          health.status === "ok" ? "connected" : "disconnected",
        );
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        setConnectionState("disconnected");
      }
    }

    void checkBackendHealth();

    return () => controller.abort();
  }, []);

  const statusText = {
    checking: "Checking backend connection…",
    connected: "Backend connected",
    disconnected: "Backend disconnected",
  }[connectionState];

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-6 text-slate-100">
      <section className="w-full max-w-xl rounded-2xl border border-slate-800 bg-slate-900 p-8 shadow-2xl shadow-black/30 sm:p-10">
        <p className="text-sm font-semibold tracking-[0.2em] text-emerald-400 uppercase">
          Codebase explorer
        </p>
        <h1 className="mt-4 text-4xl font-bold tracking-tight sm:text-5xl">
          CodeLens
        </h1>
        <p className="mt-4 leading-7 text-slate-300">
          A clearer view into how your codebases are structured.
        </p>

        <div
          aria-live="polite"
          className="mt-8 flex items-center gap-3 rounded-xl border border-slate-700 bg-slate-950/70 px-4 py-3"
        >
          <span
            aria-hidden="true"
            className={`h-3 w-3 rounded-full ${
              connectionState === "connected"
                ? "bg-emerald-400"
                : connectionState === "disconnected"
                  ? "bg-rose-400"
                  : "animate-pulse bg-amber-300"
            }`}
          />
          <p className="text-sm font-medium">{statusText}</p>
        </div>
      </section>
    </main>
  );
}

export default App;
