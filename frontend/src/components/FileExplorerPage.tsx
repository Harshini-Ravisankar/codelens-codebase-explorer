import { useMemo, useState } from "react";
import type { ReactNode } from "react";
import type { PythonFileAnalysis } from "../types/api";

interface FileExplorerProps {
  files: PythonFileAnalysis[];
  repositoryOwner: string;
  repositoryName: string;
  commitSha: string;
}

interface TreeNode {
  name: string;
  path: string;
  children: TreeNode[];
  file?: PythonFileAnalysis;
}

function buildTree(files: PythonFileAnalysis[]): TreeNode[] {
  const root: TreeNode[] = [];
  for (const file of files) {
    const parts = file.relative_path.split("/");
    let level = root;
    let path = "";
    parts.forEach((part, index) => {
      path = path ? `${path}/${part}` : part;
      let node = level.find((item) => item.name === part);
      if (!node) {
        node = { name: part, path, children: [], file: index === parts.length - 1 ? file : undefined };
        level.push(node);
      }
      level = node.children;
    });
  }
  return root;
}

function TreeItem({
  node,
  selected,
  onSelect,
  expanded,
  onToggle,
}: {
  node: TreeNode;
  selected: string;
  onSelect: (file: PythonFileAnalysis) => void;
  expanded: Set<string>;
  onToggle: (path: string) => void;
}) {
  const isFolder = node.children.length > 0;
  if (isFolder) {
    const open = expanded.has(node.path);
    return (
      <li>
        <button type="button" className="tree-folder" onClick={() => onToggle(node.path)} aria-expanded={open}>
          <span aria-hidden="true">{open ? "⌄" : "›"}</span>
          <span aria-hidden="true">▰</span>
          {node.name}
        </button>
        {open && (
          <ul>
            {node.children.map((child) => (
              <TreeItem key={child.path} node={child} selected={selected} onSelect={onSelect} expanded={expanded} onToggle={onToggle} />
            ))}
          </ul>
        )}
      </li>
    );
  }
  return (
    <li>
      <button type="button" className={`tree-file ${selected === node.path ? "tree-file-active" : ""}`} onClick={() => node.file && onSelect(node.file)}>
        <span aria-hidden="true">‹›</span>{node.name}
      </button>
    </li>
  );
}

export default function FileExplorerPage({ files, repositoryOwner, repositoryName, commitSha }: FileExplorerProps) {
  const [search, setSearch] = useState("");
  const [selectedPath, setSelectedPath] = useState(files[0]?.relative_path ?? "");
  const [expanded, setExpanded] = useState(() => new Set(files.map((file) => file.relative_path.split("/").slice(0, -1).join("/")).filter(Boolean)));

  const filtered = useMemo(
    () => files.filter((file) => file.relative_path.toLowerCase().includes(search.trim().toLowerCase())),
    [files, search],
  );
  const tree = useMemo(() => buildTree(filtered), [filtered]);
  const selected = files.find((file) => file.relative_path === selectedPath) ?? filtered[0];

  function toggle(path: string) {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  }

  if (!files.length) {
    return <section className="panel"><h2>File Explorer</h2><p className="empty-copy">No Python files are available for file-level analysis.</p></section>;
  }

  const githubFileUrl = selected
    ? `https://github.com/${repositoryOwner}/${repositoryName}/blob/${commitSha}/${selected.relative_path}`
    : "";

  return (
    <div className="explorer-layout">
      <aside className="file-browser panel">
        <div className="file-browser-header">
          <h2>Files</h2>
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search paths"
            aria-label="Search file paths"
          />
        </div>
        <nav aria-label="Repository file tree" className="tree">
          <ul>
            {tree.map((node) => (
              <TreeItem key={node.path} node={node} selected={selected?.relative_path ?? ""} onSelect={(file) => setSelectedPath(file.relative_path)} expanded={expanded} onToggle={toggle} />
            ))}
          </ul>
        </nav>
      </aside>

      {selected && (
        <section className="file-detail panel">
          <div className="file-detail-header">
            <div>
              <p className="section-kicker">{selected.status}</p>
              <h2>{selected.relative_path}</h2>
            </div>
            <a className="secondary-button" href={githubFileUrl} target="_blank" rel="noreferrer">View on GitHub ↗</a>
          </div>

          <div className="file-stat-row">
            <span>{selected.statistics.source_line_count} lines</span>
            <span>{selected.functions.length} symbols</span>
            <span>{selected.classes.length} classes</span>
            <span>{selected.imports.length} imports</span>
          </div>

          {selected.warnings.length > 0 && (
            <div className="inline-warnings">
              {selected.warnings.map((warning) => <p key={warning}>{warning}</p>)}
            </div>
          )}

          {selected.functions.length > 0 && (
            <DetailSection title="Functions and methods">
              {selected.functions.map((item) => (
                <article className="symbol-card" key={item.qualified_name}>
                  <div className="symbol-title">
                    <code>{item.qualified_name}</code>
                    <span>{item.kind.replace("_", " ")}</span>
                    {item.is_async && <span>async</span>}
                  </div>
                  {item.docstring && <p className="docstring">{item.docstring}</p>}
                  <p className="symbol-meta">Parameters: {item.parameters.map((parameter) => `${parameter.name}${parameter.annotation ? `: ${parameter.annotation}` : ""}`).join(", ") || "None"}</p>
                  {item.return_annotation && <p className="symbol-meta">Returns: {item.return_annotation}</p>}
                  <a href={`${githubFileUrl}#L${item.location.start_line}-L${item.location.end_line}`} target="_blank" rel="noreferrer">Lines {item.location.start_line}-{item.location.end_line} ↗</a>
                </article>
              ))}
            </DetailSection>
          )}

          {selected.classes.length > 0 && (
            <DetailSection title="Classes">
              {selected.classes.map((item) => (
                <article className="symbol-card" key={item.qualified_name}>
                  <div className="symbol-title"><code>{item.qualified_name}</code></div>
                  {item.bases.length > 0 && <p className="symbol-meta">Inherits: {item.bases.join(", ")}</p>}
                  {item.docstring && <p className="docstring">{item.docstring}</p>}
                  <a href={`${githubFileUrl}#L${item.location.start_line}-L${item.location.end_line}`} target="_blank" rel="noreferrer">Lines {item.location.start_line}-{item.location.end_line} ↗</a>
                </article>
              ))}
            </DetailSection>
          )}

          {selected.imports.length > 0 && (
            <DetailSection title="Imports">
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Import</th><th>Line</th><th>Scope</th></tr></thead>
                  <tbody>
                    {selected.imports.map((item, index) => (
                      <tr key={`${item.module}-${item.imported_name}-${index}`}>
                        <td><code>{item.kind === "from_import" ? `from ${item.module ?? "."} import ${item.imported_name ?? "*"}${item.alias ? ` as ${item.alias}` : ""}` : `import ${item.module ?? ""}${item.alias ? ` as ${item.alias}` : ""}`}</code></td>
                        <td><a href={`${githubFileUrl}#L${item.location.start_line}`} target="_blank" rel="noreferrer">{item.location.start_line}</a></td>
                        <td>{item.scope}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </DetailSection>
          )}
        </section>
      )}
    </div>
  );
}

function DetailSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="detail-section">
      <h3>{title}</h3>
      {children}
    </section>
  );
}
