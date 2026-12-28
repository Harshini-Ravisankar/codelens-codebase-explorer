import { useMemo, useState } from "react";
import type { UnifiedAnalysisResult } from "../types/api";

type SortKey = "path" | "incoming" | "outgoing" | "pagerank";

export default function DependencyPage({ result }: { result: UnifiedAnalysisResult }) {
  const graph = result.dependency_graph;
  const [sortKey, setSortKey] = useState<SortKey>("pagerank");
  const [ascending, setAscending] = useState(false);

  const rows = useMemo(() => {
    const sorted = [...graph.file_metrics];
    sorted.sort((a, b) => {
      const left = sortKey === "path" ? a.path : sortKey === "incoming" ? a.incoming_dependency_count : sortKey === "outgoing" ? a.outgoing_dependency_count : (a.pagerank ?? 0);
      const right = sortKey === "path" ? b.path : sortKey === "incoming" ? b.incoming_dependency_count : sortKey === "outgoing" ? b.outgoing_dependency_count : (b.pagerank ?? 0);
      const comparison = typeof left === "string" && typeof right === "string" ? left.localeCompare(right) : Number(left) - Number(right);
      return ascending ? comparison : -comparison;
    });
    return sorted;
  }, [graph.file_metrics, sortKey, ascending]);

  function sort(key: SortKey) {
    if (sortKey === key) setAscending((value) => !value);
    else {
      setSortKey(key);
      setAscending(key === "path");
    }
  }

  const pagerankMax = Math.max(...graph.file_importance_rankings.map((item) => item.score), 0.000001);

  return (
    <div className="page-stack">
      <section className="page-title-row">
        <div>
          <p className="section-kicker">Structural analysis</p>
          <h2>Dependency insights</h2>
        </div>
        <p className="heuristic-note" title="PageRank is a heuristic based on graph structure, not code quality.">PageRank is heuristic structural importance, not code quality.</p>
      </section>

      <section className="insight-grid">
        <InsightCard label="Graph nodes" value={graph.statistics.node_count} />
        <InsightCard label="Directed edges" value={graph.statistics.edge_count} />
        <InsightCard label="Circular groups" value={graph.statistics.circular_dependency_group_count} tone="amber" />
        <InsightCard label="Isolated files" value={graph.statistics.isolated_file_count} />
        <InsightCard label="Connected components" value={graph.statistics.weakly_connected_component_count} />
        <InsightCard label="PageRank" value={graph.statistics.pagerank_converged ? "Converged" : "Unavailable"} />
      </section>

      <section className="panel">
        <div className="panel-header"><div><p className="section-kicker">File metrics</p><h3>Dependency table</h3></div></div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th><button type="button" onClick={() => sort("path")}>File</button></th>
                <th><button type="button" onClick={() => sort("incoming")}>Incoming</button></th>
                <th><button type="button" onClick={() => sort("outgoing")}>Outgoing</button></th>
                <th><button type="button" onClick={() => sort("pagerank")}>PageRank</button></th>
                <th>Indicators</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.path}>
                  <td><code>{row.path}</code></td>
                  <td>{row.incoming_dependency_count}</td>
                  <td>{row.outgoing_dependency_count}</td>
                  <td>{row.pagerank?.toFixed(6) ?? "—"}</td>
                  <td>
                    {row.is_entry_point && <span className="indicator">Entry point</span>}
                    {row.is_isolated && <span className="indicator indicator-muted">Isolated</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="two-column">
        <div className="panel">
          <div className="panel-header"><div><p className="section-kicker">Importance</p><h3>PageRank ranking</h3></div></div>
          {graph.file_importance_rankings.length ? (
            <div className="ranking-list">
              {graph.file_importance_rankings.map((item) => (
                <div className="ranking-row" key={item.path}>
                  <span className="rank-number">#{item.rank}</span>
                  <code>{item.path}</code>
                  <div className="mini-bar"><span style={{ width: `${(item.score / pagerankMax) * 100}%` }} /></div>
                  <strong>{item.score.toFixed(4)}</strong>
                </div>
              ))}
            </div>
          ) : <p className="empty-copy">PageRank scores are unavailable.</p>}
        </div>
        <div className="panel">
          <div className="panel-header"><div><p className="section-kicker">Structure</p><h3>Circular dependencies</h3></div></div>
          {graph.circular_dependency_groups.length ? (
            <ul className="group-list">{graph.circular_dependency_groups.map((group, index) => <li key={index}>{group.map((path) => <code key={path}>{path}</code>)}</li>)}</ul>
          ) : <p className="empty-copy">No circular dependency groups detected.</p>}
        </div>
      </section>

      <section className="two-column">
        <FindingPanel title="External imports" items={graph.external_imports.map((item) => `${item.source_path}:${item.line} — ${item.top_level_name} (${item.classification})`)} />
        <FindingPanel title="Unresolved imports" items={graph.unresolved_imports.map((item) => `${item.source_path}:${item.line} — ${item.reason}`)} />
      </section>

      <section className="two-column">
        <FindingPanel title="Ambiguous imports" items={graph.ambiguous_import_warnings.map((item) => `${item.source_path}:${item.line} — ${item.reason}`)} />
        <FindingPanel title="Dependency-first order" items={graph.dependency_first_order ?? []} />
      </section>

      {graph.weakly_connected_components.length > 0 && (
        <FindingPanel title="Weakly connected components" items={graph.weakly_connected_components.map((component, index) => `Component ${index + 1}: ${component.join(", ")}`)} />
      )}
    </div>
  );
}

function InsightCard({ label, value, tone = "teal" }: { label: string; value: string | number; tone?: "teal" | "amber" }) {
  return <div className={`insight-card insight-${tone}`}><span>{label}</span><strong>{value}</strong></div>;
}

function FindingPanel({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="panel">
      <div className="panel-header"><div><p className="section-kicker">Findings</p><h3>{title}</h3></div><span className="count-badge">{items.length}</span></div>
      {items.length ? <ul className="finding-list">{items.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul> : <p className="empty-copy">None reported.</p>}
    </div>
  );
}
