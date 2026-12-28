import type {
  ApiErrorPayload,
  CapabilitiesResponse,
  HealthResponse,
  UnifiedAnalysisResult,
} from "../types/api";

const apiBaseUrl = (
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000"
).replace(/\/+$/, "");

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

async function parseError(response: Response): Promise<ApiErrorPayload | null> {
  try {
    const payload = (await response.json()) as ApiErrorPayload;
    return payload.error ? payload : null;
  } catch {
    return null;
  }
}

export async function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const response = await fetch(`${apiBaseUrl}/api/health`, { signal });
  if (!response.ok) throw new ApiError("BACKEND_UNAVAILABLE", "Backend is unavailable.", response.status);
  return (await response.json()) as HealthResponse;
}

export async function getCapabilities(signal?: AbortSignal): Promise<CapabilitiesResponse> {
  const response = await fetch(`${apiBaseUrl}/api/capabilities`, { signal });
  if (!response.ok) throw new ApiError("BACKEND_UNAVAILABLE", "Could not load backend capabilities.", response.status);
  return (await response.json()) as CapabilitiesResponse;
}

export async function analyzeRepository(
  repositoryUrl: string,
  signal?: AbortSignal,
): Promise<UnifiedAnalysisResult> {
  const response = await fetch(`${apiBaseUrl}/api/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ repository_url: repositoryUrl }),
    signal,
  });

  if (!response.ok) {
    const payload = await parseError(response);
    if (payload) throw new ApiError(payload.error.code, payload.error.message, response.status);
    throw new ApiError("UNEXPECTED_ERROR", "The analysis request failed.", response.status);
  }

  return (await response.json()) as UnifiedAnalysisResult;
}

export function isValidGitHubRepositoryUrl(value: string): boolean {
  if (!value || value !== value.trim()) return false;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:" || url.hostname !== "github.com") return false;
    if (url.username || url.password || url.search || url.hash) return false;
    const parts = url.pathname.split("/").filter(Boolean);
    if (parts.length !== 2) return false;
    return /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/.test(parts[0])
      && /^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?$/.test(parts[1].replace(/\.git$/, ""));
  } catch {
    return false;
  }
}
