# Dependency graph and import resolution

The dependency service consumes `PythonFileAnalysis` results; it never reparses
source or imports repository modules. Each analyzed `.py` path is a graph node.
An edge `A -> B` means source file A imports source file B. If A imports B
multiple times, the graph has one edge with all import occurrences, source
lines, aliases, and import types retained as edge metadata.

## Resolution rules

- Absolute imports first look for an exact repository module path, including
  package `__init__.py` files. A leading `src/` is treated as a common source
  root, so `src/package/module.py` can resolve as `package.module`; the full
  `src.package.module` name is also indexed.
- Relative imports use the importing file's package path. One leading dot
  starts at the current package; each additional dot moves up one package.
  Imports that climb beyond the known package root are unresolved.
- `from package import name` is checked as both a possible `package.name`
  submodule and an exported top-level symbol in the package analysis. If both
  are present, the result is reported as ambiguous and no edge is guessed.
- A module name mapping to multiple repository files, or a namespace-package
  directory without a unique file target, is reported as ambiguous.
- An exact module already present in the repository takes precedence over an
  external classification. A missing path inside a known repository namespace
  is unresolved. A root in Python's standard-library module list is classified
  as standard library. Other unknown absolute roots are labeled **likely
  third-party**, not guaranteed external.

Aliases are preserved as import metadata; they do not change the resolved
module. Each imported name in a `from` statement is resolved separately.

## Limitations

Static import syntax cannot reliably reveal imports built with `importlib`,
`__import__`, computed names, plugin discovery, custom `sys.path` edits,
editable installs, or runtime-generated modules. Namespace packages without
`__init__.py` do not map to a unique file node. `from package import name` can
also expose dynamic package attributes that are not declared in the parsed
AST; those are reported as ambiguous rather than guessed. The standard-library
classification follows the Python version running the analyzer. No repository
code is executed or imported.

## Graph algorithms and costs

Let V be the number of Python files, E the number of unique internal file
edges, and I the number of import occurrences.

- Building the module index and graph takes O(V + I) expected time, excluding
  path-string sorting; the graph and import metadata use O(V + E + I) space.
- In-degree, out-degree, isolated-file checks, and edge summaries take
  O(V + E).
- Strongly connected components and weakly connected components each take
  O(V + E). Circular groups are SCCs with multiple files, plus self-loop
  singletons. The service does not enumerate every possible cycle.
- Lexicographical topological ordering takes O((V + E) log V) due to
  deterministic tie-breaking; reversing it gives dependency-first order. Both
  are unavailable when the graph contains a cycle.
- PageRank uses at most 100 iterations by default, approximately O(k * (V +
  E)) time for k iterations and O(V + E) working space. A non-convergence
  result is reported without failing graph construction.
- Most-imported files and importance rankings are sorted in O(V log V).

Incoming dependency counts and PageRank are structural heuristics; neither is
proof that a file is architecturally important.

## Lightweight PageRank

NetworkX 3.5's `nx.pagerank` implementation attempts to use its SciPy-backed
numerical path and failed in the current environment because NumPy and SciPy
were not installed. NumPy and SciPy are not needed for this feature, so the
dependency engine now uses a small standard-library implementation after
NetworkX builds and analyzes the directed graph. This avoids adding heavy
numerical dependencies to the backend and keeps the initial free-hosting
footprint simpler.

The algorithm initializes every node uniformly and repeatedly calculates:

```text
new_rank(node) =
    (1 - damping) / V
    + damping * dangling_rank / V
    + damping * sum(
        rank(source) / outgoing_count(source)
        for source in predecessors(node)
      )
```

The default damping factor is `0.85`, with `100` maximum iterations and a
`1e-6` convergence tolerance. The tolerance compares the sum of absolute score
changes across all nodes. Dangling nodes have no outgoing edges; their rank is
redistributed equally to every node. Single-node graphs receive a score of
`1.0`, empty graphs receive no scores, and final scores are renormalized so
their sum is approximately `1`.

For example, consider four files:

```text
app.py -> service.py -> storage.py
app.py -> models.py
models.py -> storage.py
```

`app.py` starts with equal PageRank, then contributes rank through both
outgoing edges. `models.py` and `service.py` receive rank from `app.py`,
while `storage.py` receives rank from both `models.py` and `service.py`.
`storage.py` is the dangling node, so if iteration leaves rank there, that
rank is also redistributed evenly across all four files. Circular edges keep
rank within the cycle, and disconnected nodes are handled independently by
the same iteration.

The implementation does not silently return incoming dependency counts.
If the bounded iteration limit is reached before convergence, the graph output
keeps its nodes and structural metrics but marks `pagerank_converged` as false,
sets PageRank values to `null`, and adds an explicit warning.
