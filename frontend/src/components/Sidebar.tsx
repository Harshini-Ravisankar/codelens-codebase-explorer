export type NavigationPage = "overview" | "files" | "dependencies";

interface SidebarProps {
  collapsed: boolean;
  activePage: NavigationPage;
  onToggle: () => void;
  onNavigate: (page: NavigationPage) => void;
}

const availableItems: Array<{ id: NavigationPage; label: string; icon: string }> = [
  { id: "overview", label: "Overview", icon: "▦" },
  { id: "files", label: "File Explorer", icon: "⌘" },
  { id: "dependencies", label: "Dependencies", icon: "⌁" },
];

export default function Sidebar({
  collapsed,
  activePage,
  onToggle,
  onNavigate,
}: SidebarProps) {
  return (
    <aside className={`sidebar ${collapsed ? "sidebar-collapsed" : ""}`}>
      <div className="brand">
        <div className="brand-mark" aria-hidden="true">C</div>
        {!collapsed && <span>CodeLens</span>}
      </div>

      <nav aria-label="Primary navigation">
        <div className="nav-label">{collapsed ? "" : "Workspace"}</div>
        {availableItems.map((item) => (
          <button
            type="button"
            key={item.id}
            className={`nav-item ${activePage === item.id ? "nav-item-active" : ""}`}
            onClick={() => onNavigate(item.id)}
            aria-current={activePage === item.id ? "page" : undefined}
            title={collapsed ? item.label : undefined}
          >
            <span className="nav-icon" aria-hidden="true">{item.icon}</span>
            {!collapsed && <span>{item.label}</span>}
          </button>
        ))}

        <div className="nav-label nav-label-soon">{collapsed ? "" : "Coming soon"}</div>
        {[
          ["Interactive Graph", "◎"],
          ["AI Assistant", "✦"],
          ["Code Metrics", "↗"],
          ["Onboarding", "◎"],
        ].map(([label, icon]) => (
          <button type="button" className="nav-item nav-item-disabled" disabled key={label} title={collapsed ? `${label} — coming soon` : undefined}>
            <span className="nav-icon" aria-hidden="true">{icon}</span>
            {!collapsed && (
              <>
                <span>{label}</span>
                <span className="soon-badge">Soon</span>
              </>
            )}
          </button>
        ))}
      </nav>

      <button type="button" className="sidebar-toggle" onClick={onToggle} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
        {collapsed ? "›" : "‹"}
      </button>
    </aside>
  );
}
