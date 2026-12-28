import { useState, type FormEvent } from "react";
import type { CapabilitiesResponse } from "../types/api";

interface RepositorySubmitProps {
  capabilities: CapabilitiesResponse | null;
  loading: boolean;
  onSubmit: (url: string) => void;
  onExample: (url: string) => void;
  validationError: string | null;
  coldStartHint: boolean;
}

export default function RepositorySubmit({
  capabilities,
  loading,
  onSubmit,
  onExample,
  validationError,
  coldStartHint,
}: RepositorySubmitProps) {
  const [url, setUrl] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!loading) onSubmit(url);
  }

  return (
    <section className="submit-panel" aria-labelledby="submit-title">
      <div>
        <p className="section-kicker">Repository intake</p>
        <h2 id="submit-title">Analyze a public repository</h2>
      </div>
      <form className="submit-form" onSubmit={submit}>
        <label htmlFor="repository-url">GitHub repository URL</label>
        <div className="input-row">
          <input
            id="repository-url"
            type="url"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            placeholder="https://github.com/owner/repository"
            aria-invalid={Boolean(validationError)}
            aria-describedby={validationError ? "repository-error" : "repository-help"}
            disabled={loading}
          />
          <button type="submit" className="primary-button" disabled={loading}>
            {loading ? "Analyzing…" : "Analyze repository"}
          </button>
        </div>
        <div className="submit-meta">
          <span id="repository-help">
            Public HTTPS GitHub URL
          </span>
          <button type="button" className="text-button" onClick={() => {
            const exampleUrl = "https://github.com/pallets/itsdangerous";
            setUrl(exampleUrl);
            onExample(exampleUrl);
          }} disabled={loading}>
            Use example repository
          </button>
        </div>
        {validationError && <p id="repository-error" className="form-error" role="alert">{validationError}</p>}
        {loading && coldStartHint && (
          <p className="cold-start-note" role="status">
            The backend may be waking from a free-host cold start. This can take a little longer.
          </p>
        )}
      </form>
      {capabilities && (
        <div className="capabilities-strip" aria-label="Analysis capabilities">
          <span><strong>{capabilities.supported_languages.join(", ")}</strong> supported</span>
          <span>Up to <strong>{capabilities.repository_limits.max_repository_files}</strong> files</span>
          <span><strong>{Math.round(capabilities.repository_limits.max_total_download_bytes / 1048576)} MB</strong> download limit</span>
        </div>
      )}
    </section>
  );
}
