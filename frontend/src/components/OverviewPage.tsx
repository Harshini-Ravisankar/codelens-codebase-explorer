import type { UnifiedAnalysisResult } from "../types/api";
import StatCard from "./StatCard";

interface OverviewProps {
  result: UnifiedAnalysisResult;
  onExport: () => void;
}

export default function OverviewPage({ result, onExport }: OverviewProps) {
  const githubUrl = `https://github.com/${result.repository_owner}/${result.repository_name}/tree/${result.commit_sha}`;
  const graph = result.dependency_graph;
  const coverage = result.coverage;

  return (
    <div className="page-stack">
      <section className="repository-summary">
        <div>
          <p className="section-kicker">Repository overview</p>
          <h2>{result.repository_owner}/{result.repository_name}</h2>
          {result.repository_description && <p className="repository-description">{result.repository_description}</p>}
        </div>
        <div className="summary-actions">
          <a className="secondary-button" href={githubUrl} target="_blank" rel="noreferrer">View commit on GitHub ↗</a>
          <button type="button" className="primary-button" onClick={onExport}>Export JSON</button>
        </div>
      </section>

      <section className="meta-grid" aria-label="Repository metadata">
        <div><span>Default branch</span><strong>{result.default_branch}</strong></div>
        <div><span>Analyzed commit</span><code title={result.commit_sha}>{result.commit_sha.slice(0, 12)}</code></div>
        <div><span>Original repository</span><a href={result.repository_url} target="_blank" rel="noreferrer">Open ↗</a></div>
      </section>

      <section className="stat-grid" aria-label="Repository statistics">
        <StatCard label="Retrieved files" value={result.retrieved_file_count} detail={`${coverage.skipped_file_count} skipped`} />
        <StatCard label="Analyzed Python" value={result.analyzed_python_file_count} detail={`${coverage.failed_file_count} failed`} tone="blue" />
        <StatCard label="Source lines" value={result.total_source_lines} detail="Across analyzed Python files" tone="amber" />
        <StatCard label="Functions" value={result.function_count} detail={`${result.method_count} methods`} />
        <StatCard label="Classes" value={result.class_count} detail={`${result.import_count} imports`} tone="blue" />
        <StatCard label="Circular groups" value={result.circular_dependency_groups.length} detail={`${graph.statistics.weakly_connected_component_count} components`} tone="amber" />
      </section>

      <section className="two-column">
        <div className="panel">
          <div className="panel-header">
            <div>
              <p className="section-kicker">Coverage</p>
              <h3>Analysis coverage</h3>
            </div>
          </div>
          <div className="coverage-list">
            <CoverageBar label="Analyzed" count={coverage.analyzed_python_file_count} total={coverage.python_candidate_count} tone="teal" />
            <CoverageBar label="Skipped" count={coverage.skipped_file_count} total={coverage.retrieved_file_count} tone="blue" />
            <CoverageBar label="Failed" count={coverage.failed_file_count} total={coverage.python_candidate_count} tone="amber" />
          </div>
        </div>
        <div className="panel">
          <div className="panel-header">
            <div>
              <p className="section-kicker">Entry points</p>
              <h3>Potential entry points</h3>
            </div>
            <span className="count-badge">{result.entry_point_files.length}</span>
          </div>
          {result.entry_point_files.length ? (
            <ul className="path-list">
              {result.entry_point_files.map((path) => <li key={path}><code>{path}</code></li>)}
            </ul>
          ) : <p className="empty-copy">No entry-point guards were detected.</p>}
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <p className="section-kicker">Warnings</p>
            <h3>Analysis warnings</h3>
          </div>
          <span className="count-badge">{result.analysis_warnings.length}</span>
        </div>
        {result.analysis_warnings.length ? (
          <ul className="warning-list">
            {result.analysis_warnings.map((warning, index) => (
              <li key={`${warning.path}-${warning.message}-${index}`}>
                {warning.path && <code>{warning.path}</code>}
                <span>{warning.message}</span>
              </li>
            ))}
          </ul>
        ) : <p className="empty-copy">No analysis warnings were reported.</p>}
        {coverage.failed_file_count > 0 && (
          <p className="partial-note">Partial analysis: some Python files could not be parsed or exceeded limits.</p>
        )}
      </section>
    </div>
  );
}

function CoverageBar({ label, count, total, tone }: { label: string; count: number; total: number; tone: "teal" | "blue" | "amber" }) {
  const percent = total > 0 ? Math.round((count / total) * 100) : 0;
  return (
    <div className="coverage-row">
      <div><span>{label}</span><strong>{count}</strong></div>
      <div className="coverage-track"><span className={`coverage-fill coverage-${tone}`} style={{ width: `${percent}%` }} /></div>
    </div>
  );
}
