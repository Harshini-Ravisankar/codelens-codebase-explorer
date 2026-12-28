export type ConnectionState = "checking" | "connected" | "disconnected";

interface HeaderProps {
  connectionState: ConnectionState;
  repositoryName?: string;
  onMenu: () => void;
}

export default function Header({ connectionState, repositoryName, onMenu }: HeaderProps) {
  const label = {
    checking: "Checking backend",
    connected: "Backend connected",
    disconnected: "Backend unavailable",
  }[connectionState];

  return (
    <header className="app-header">
      <button type="button" className="mobile-menu" onClick={onMenu} aria-label="Open navigation">☰</button>
      <div>
        <p className="header-eyebrow">Codebase workspace</p>
        <h1>{repositoryName ?? "Repository analysis"}</h1>
      </div>
      <div className={`connection-pill connection-${connectionState}`} title={label}>
        <span className="connection-dot" aria-hidden="true" />
        {label}
      </div>
    </header>
  );
}
