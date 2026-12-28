"""Resolve AST imports and build deterministic file-level dependency graphs."""

import sys
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Literal

import networkx as nx

from app.models.dependency_graph import (
    AmbiguousImportWarning,
    DependencyAnalysisWarning,
    DependencyEdge,
    DependencyGraphResult,
    DependencyGraphStatistics,
    ExternalImport,
    FileDependencyMetrics,
    FileImportanceRanking,
    GraphNode,
    ImportOccurrence,
    UnresolvedImport,
)
from app.models.python_analysis import ImportAnalysis, PythonFileAnalysis

ResolutionKind = Literal[
    "internal",
    "standard_library",
    "likely_third_party",
    "unresolved",
    "ambiguous",
]


@dataclass(frozen=True)
class _Resolution:
    """Outcome of resolving one AST import alias."""

    kind: ResolutionKind
    target_path: str | None = None
    reason: str | None = None
    candidates: tuple[str, ...] = ()
    top_level_name: str | None = None


class DependencyService:
    """Build file dependencies from existing Python AST analysis results."""

    @staticmethod
    def lightweight_pagerank(
        graph: nx.DiGraph,
        *,
        damping: float = 0.85,
        max_iterations: int = 100,
        tolerance: float = 1e-6,
    ) -> tuple[dict[str, float], bool]:
        """Calculate normalized PageRank using only Python standard-library operations.

        The implementation iterates over NetworkX's directed graph, but does not
        call NetworkX's SciPy-based PageRank implementation. Dangling nodes evenly
        redistribute their current rank; all graph nodes receive a common teleport
        component. Complexity is O(k * (V + E)), where k is the iteration count.
        """

        nodes = sorted(graph.nodes())
        node_count = len(nodes)
        if node_count == 0:
            return {}, True
        if node_count == 1:
            return {nodes[0]: 1.0}, True
        if (
            isinstance(damping, bool)
            or not isinstance(damping, (int, float))
            or not 0.0 < float(damping) < 1.0
        ):
            raise ValueError("PageRank damping must be between 0 and 1.")
        if (
            isinstance(max_iterations, bool)
            or not isinstance(max_iterations, int)
            or max_iterations < 1
        ):
            raise ValueError("PageRank maximum iterations must be a positive integer.")
        if (
            isinstance(tolerance, bool)
            or not isinstance(tolerance, (int, float))
            or float(tolerance) <= 0.0
        ):
            raise ValueError("PageRank tolerance must be positive.")

        damping = float(damping)
        tolerance = float(tolerance)
        scores = {node: 1.0 / node_count for node in nodes}
        teleport = (1.0 - damping) / node_count

        for _ in range(max_iterations):
            dangling_rank = sum(
                scores[node]
                for node in nodes
                if graph.out_degree(node) == 0
            )
            dangling_share = damping * dangling_rank / node_count
            new_scores: dict[str, float] = {}

            for node in nodes:
                incoming_rank = sum(
                    scores[source] / graph.out_degree(source)
                    for source in graph.predecessors(node)
                )
                new_scores[node] = (
                    teleport
                    + dangling_share
                    + damping * incoming_rank
                )

            difference = sum(
                abs(new_scores[node] - scores[node])
                for node in nodes
            )
            scores = new_scores
            if difference < tolerance:
                break
        else:
            return {}, False

        score_total = sum(scores.values())
        if score_total > 0.0:
            scores = {
                node: scores[node] / score_total
                for node in nodes
            }
        return scores, True

    def build_graph(
        self,
        analyses: Iterable[PythonFileAnalysis],
    ) -> DependencyGraphResult:
        """Create a directed graph where each edge means source imports target."""

        supported_analyses: dict[str, PythonFileAnalysis] = {}
        warnings: list[DependencyAnalysisWarning] = []
        for analysis in analyses:
            path = analysis.relative_path
            if not path.casefold().endswith(".py"):
                warnings.append(
                    DependencyAnalysisWarning(
                        path=path,
                        message="Skipped a file that is not a Python source file.",
                    )
                )
                continue
            if path in supported_analyses:
                raise ValueError(f"Duplicate repository file path: {path}")
            supported_analyses[path] = analysis
            if analysis.status != "analyzed":
                warnings.extend(
                    DependencyAnalysisWarning(path=path, message=message)
                    for message in analysis.warnings
                )

        paths = sorted(supported_analyses)
        module_index, package_names, file_modules = self._build_module_index(paths)
        package_files = self._build_package_file_index(paths, file_modules)
        exported_names = {
            path: self._exported_module_names(analysis)
            for path, analysis in supported_analyses.items()
        }

        graph = nx.DiGraph()
        graph.add_nodes_from(paths)
        edge_imports: dict[tuple[str, str], list[ImportOccurrence]] = defaultdict(list)
        external_imports: list[ExternalImport] = []
        unresolved_imports: list[UnresolvedImport] = []
        ambiguous_imports: list[AmbiguousImportWarning] = []

        for source_path in paths:
            analysis = supported_analyses[source_path]
            for imported in analysis.imports:
                occurrence = self._occurrence(source_path, imported)
                resolution = self._resolve_import(
                    source_path,
                    imported,
                    module_index,
                    package_names,
                    file_modules,
                    package_files,
                    exported_names,
                )
                if resolution.kind == "internal" and resolution.target_path:
                    graph.add_edge(source_path, resolution.target_path)
                    edge_imports[(source_path, resolution.target_path)].append(
                        occurrence
                    )
                elif resolution.kind in {"standard_library", "likely_third_party"}:
                    external_imports.append(
                        ExternalImport(
                            **occurrence.model_dump(),
                            classification=resolution.kind,
                            top_level_name=resolution.top_level_name or "",
                        )
                    )
                elif resolution.kind == "unresolved":
                    unresolved_imports.append(
                        UnresolvedImport(
                            **occurrence.model_dump(),
                            reason=resolution.reason or "Import target was not found.",
                        )
                    )
                else:
                    ambiguous_imports.append(
                        AmbiguousImportWarning(
                            **occurrence.model_dump(),
                            reason=resolution.reason
                            or "Import has multiple plausible interpretations.",
                            candidate_paths=list(resolution.candidates),
                        )
                    )

        edges = [
            DependencyEdge(
                source=source,
                target=target,
                imports=sorted(imports, key=self._occurrence_sort_key),
            )
            for (source, target), imports in sorted(edge_imports.items())
        ]

        components = self._sorted_components(
            nx.strongly_connected_components(graph)
        )
        circular_components = [
            component
            for component in components
            if len(component) > 1 or graph.has_edge(component[0], component[0])
        ]
        weak_components = self._sorted_components(
            nx.weakly_connected_components(graph)
        )

        analysis_warnings = sorted(
            warnings,
            key=lambda warning: (warning.path, warning.message),
        )
        if circular_components:
            analysis_warnings.append(
                DependencyAnalysisWarning(
                    path="",
                    message=(
                        "Topological ordering is unavailable because the graph "
                        "contains circular dependencies."
                    ),
                )
            )

        topological_order: list[str] | None
        dependency_first_order: list[str] | None
        if circular_components:
            topological_order = None
            dependency_first_order = None
        else:
            topological_order = list(
                nx.lexicographical_topological_sort(graph, key=str)
            )
            dependency_first_order = list(reversed(topological_order))

        pagerank_scores, pagerank_converged = (
            self.lightweight_pagerank(graph)
        )
        if not pagerank_converged:
            analysis_warnings.append(
                DependencyAnalysisWarning(
                    path="",
                    message="PageRank did not converge; importance scores are unavailable.",
                )
            )

        incoming_counts = dict(graph.in_degree())
        outgoing_counts = dict(graph.out_degree())
        file_metrics = [
            FileDependencyMetrics(
                path=path,
                incoming_dependency_count=incoming_counts[path],
                outgoing_dependency_count=outgoing_counts[path],
                is_isolated=incoming_counts[path] == 0 and outgoing_counts[path] == 0,
                is_entry_point=bool(supported_analyses[path].entry_points),
                pagerank=pagerank_scores.get(path),
            )
            for path in paths
        ]

        importance_order = sorted(
            pagerank_scores,
            key=lambda path: (-pagerank_scores[path], path),
        )
        importance_rankings = [
            FileImportanceRanking(
                path=path,
                score=pagerank_scores[path],
                rank=rank,
            )
            for rank, path in enumerate(importance_order, start=1)
        ]
        most_imported = sorted(
            paths,
            key=lambda path: (-incoming_counts[path], path),
        )

        external_imports.sort(key=self._finding_sort_key)
        unresolved_imports.sort(key=self._finding_sort_key)
        ambiguous_imports.sort(key=self._finding_sort_key)
        nodes = [
            GraphNode(
                path=path,
                analysis_status=supported_analyses[path].status,
                is_entry_point=bool(supported_analyses[path].entry_points),
            )
            for path in paths
        ]

        statistics = DependencyGraphStatistics(
            node_count=graph.number_of_nodes(),
            edge_count=graph.number_of_edges(),
            internal_import_occurrence_count=sum(
                len(edge.imports) for edge in edges
            ),
            external_import_count=len(external_imports),
            unresolved_import_count=len(unresolved_imports),
            ambiguous_import_count=len(ambiguous_imports),
            strongly_connected_component_count=len(components),
            circular_dependency_group_count=len(circular_components),
            weakly_connected_component_count=len(weak_components),
            isolated_file_count=sum(
                metric.is_isolated for metric in file_metrics
            ),
            pagerank_converged=pagerank_converged,
        )

        return DependencyGraphResult(
            nodes=nodes,
            edges=edges,
            file_metrics=file_metrics,
            statistics=statistics,
            strongly_connected_components=components,
            circular_dependency_groups=circular_components,
            weakly_connected_components=weak_components,
            external_imports=external_imports,
            unresolved_imports=unresolved_imports,
            ambiguous_import_warnings=ambiguous_imports,
            topological_order=topological_order,
            dependency_first_order=dependency_first_order,
            most_imported_files=most_imported,
            file_importance_rankings=importance_rankings,
            analysis_warnings=analysis_warnings,
        )

    @staticmethod
    def _occurrence(source_path: str, imported: ImportAnalysis) -> ImportOccurrence:
        return ImportOccurrence(
            source_path=source_path,
            line=imported.location.start_line,
            import_type=imported.kind,
            module=imported.module,
            imported_name=imported.imported_name,
            alias=imported.alias,
            relative_level=imported.relative_level,
        )

    @staticmethod
    def _occurrence_sort_key(occurrence: ImportOccurrence) -> tuple[object, ...]:
        return (
            occurrence.line,
            occurrence.import_type,
            occurrence.module or "",
            occurrence.imported_name or "",
            occurrence.alias or "",
            occurrence.relative_level,
        )

    @staticmethod
    def _finding_sort_key(finding: object) -> tuple[object, ...]:
        return (
            getattr(finding, "source_path"),
            getattr(finding, "line"),
            getattr(finding, "import_type"),
            getattr(finding, "module") or "",
            getattr(finding, "imported_name") or "",
            getattr(finding, "alias") or "",
        )

    @staticmethod
    def _build_module_index(
        paths: list[str],
    ) -> tuple[dict[str, list[str]], set[str], dict[str, str]]:
        module_paths: dict[str, set[str]] = defaultdict(set)
        package_names: set[str] = set()
        file_modules: dict[str, str] = {}

        for path in paths:
            parts = path[:-3].split("/")
            is_package_initializer = parts[-1] == "__init__"
            module_parts = parts[:-1] if is_package_initializer else parts
            aliases: list[list[str]] = []
            if module_parts and module_parts[0] == "src":
                stripped = module_parts[1:]
                if stripped:
                    aliases.append(stripped)
                aliases.append(module_parts)
            else:
                aliases.append(module_parts)

            names = [
                ".".join(alias_parts)
                for alias_parts in aliases
                if alias_parts and all(alias_parts)
            ]
            if names:
                file_modules[path] = names[0]
                for name in names:
                    module_paths[name].add(path)

            directory_parts = path.split("/")[:-1]
            directory_aliases: list[list[str]] = []
            if directory_parts and directory_parts[0] == "src":
                stripped_dirs = directory_parts[1:]
                if stripped_dirs:
                    directory_aliases.append(stripped_dirs)
                directory_aliases.append(directory_parts)
            else:
                directory_aliases.append(directory_parts)
            for directories in directory_aliases:
                for index in range(1, len(directories) + 1):
                    package_names.add(".".join(directories[:index]))

        return (
            {
                module: sorted(candidates)
                for module, candidates in module_paths.items()
            },
            package_names,
            file_modules,
        )

    @staticmethod
    def _build_package_file_index(
        paths: list[str],
        file_modules: dict[str, str],
    ) -> dict[str, list[str]]:
        package_files: dict[str, list[str]] = defaultdict(list)
        for path in paths:
            module = file_modules.get(path)
            if module is None:
                continue
            parts = module.split(".")
            for index in range(1, len(parts)):
                package_files[".".join(parts[:index])].append(path)
        return {
            package: sorted(set(files))
            for package, files in package_files.items()
        }

    @staticmethod
    def _exported_module_names(analysis: PythonFileAnalysis) -> set[str]:
        exported = {
            function.name
            for function in analysis.functions
            if function.kind == "module_function"
        }
        exported.update(
            class_analysis.name
            for class_analysis in analysis.classes
            if "." not in class_analysis.qualified_name
        )
        exported.update(variable.name for variable in analysis.module_variables)
        for imported in analysis.imports:
            if imported.scope != "<module>":
                continue
            if imported.kind == "import":
                bound_name = imported.alias or (imported.module or "").split(".")[0]
            else:
                bound_name = imported.alias or imported.imported_name or ""
            if bound_name:
                exported.add(bound_name)
        return exported

    def _resolve_import(
        self,
        source_path: str,
        imported: ImportAnalysis,
        module_index: dict[str, list[str]],
        package_names: set[str],
        file_modules: dict[str, str],
        package_files: dict[str, list[str]],
        exported_names: dict[str, set[str]],
    ) -> _Resolution:
        if imported.kind == "import":
            module = imported.module or ""
            return self._resolve_module(
                module,
                module_index,
                package_names,
                package_files,
            )

        base_module = self._from_import_base(
            source_path,
            imported,
            file_modules,
        )
        if base_module is None:
            return _Resolution(
                kind="unresolved",
                reason="Relative import goes beyond the known package root.",
            )
        if imported.imported_name == "*":
            return self._resolve_module(
                base_module,
                module_index,
                package_names,
                package_files,
            )

        base_paths = module_index.get(base_module, [])
        child_module = (
            f"{base_module}.{imported.imported_name}"
            if base_module
            else imported.imported_name or ""
        )
        child_paths = module_index.get(child_module, [])
        symbol_paths = [
            path
            for path in base_paths
            if imported.imported_name in exported_names.get(path, set())
        ]

        if len(child_paths) > 1:
            return _Resolution(
                kind="ambiguous",
                reason="The imported submodule maps to multiple repository files.",
                candidates=tuple(child_paths),
            )
        if child_paths and symbol_paths:
            return _Resolution(
                kind="ambiguous",
                reason=(
                    "The from-import name matches both a submodule and an "
                    "exported symbol."
                ),
                candidates=tuple(sorted({*child_paths, *symbol_paths})),
            )
        if child_paths:
            return _Resolution(kind="internal", target_path=child_paths[0])
        if len(symbol_paths) == 1 and len(base_paths) == 1:
            return _Resolution(kind="internal", target_path=base_paths[0])
        if symbol_paths:
            return _Resolution(
                kind="ambiguous",
                reason="The imported symbol is exported by multiple package files.",
                candidates=tuple(sorted(set(symbol_paths))),
            )
        if imported.relative_level > 0 and len(base_paths) == 1:
            return _Resolution(kind="internal", target_path=base_paths[0])
        if base_paths:
            return _Resolution(
                kind="ambiguous",
                reason=(
                    "The name may be a dynamically exported package symbol "
                    "or a submodule not present in the file index."
                ),
                candidates=tuple(base_paths),
            )
        if base_module in package_names:
            candidates = package_files.get(base_module, [])
            return _Resolution(
                kind="ambiguous",
                reason=(
                    "The namespace package has no initializer file, so the "
                    "imported attribute cannot be identified confidently."
                ),
                candidates=tuple(candidates),
            )
        return self._classify_external_or_unresolved(
            base_module,
            module_index,
            package_names,
            package_files,
        )

    @staticmethod
    def _from_import_base(
        source_path: str,
        imported: ImportAnalysis,
        file_modules: dict[str, str],
    ) -> str | None:
        if imported.relative_level == 0:
            return imported.module or ""

        module = file_modules.get(source_path)
        if module is None:
            return None
        module_parts = module.split(".")
        if source_path.endswith("/__init__.py") or source_path == "__init__.py":
            package_parts = module_parts
        else:
            package_parts = module_parts[:-1]

        levels_to_remove = imported.relative_level - 1
        if levels_to_remove >= len(package_parts):
            return None
        if levels_to_remove:
            package_parts = package_parts[:-levels_to_remove]
        if imported.module:
            package_parts.extend(imported.module.split("."))
        return ".".join(package_parts)

    def _resolve_module(
        self,
        module: str,
        module_index: dict[str, list[str]],
        package_names: set[str],
        package_files: dict[str, list[str]],
    ) -> _Resolution:
        candidates = module_index.get(module, [])
        if len(candidates) == 1:
            return _Resolution(kind="internal", target_path=candidates[0])
        if len(candidates) > 1:
            return _Resolution(
                kind="ambiguous",
                reason="The module name maps to multiple repository files.",
                candidates=tuple(candidates),
            )
        if module in package_names:
            return _Resolution(
                kind="ambiguous",
                reason=(
                    "The import resolves to a namespace package directory without "
                    "a unique Python file."
                ),
                candidates=tuple(package_files.get(module, [])),
            )
        return self._classify_external_or_unresolved(
            module,
            module_index,
            package_names,
            package_files,
        )

    @staticmethod
    def _classify_external_or_unresolved(
        module: str,
        module_index: dict[str, list[str]],
        package_names: set[str],
        package_files: dict[str, list[str]],
    ) -> _Resolution:
        top_level_name = module.split(".", maxsplit=1)[0] if module else ""
        if not top_level_name:
            return _Resolution(
                kind="unresolved",
                reason="The import has no resolvable module name.",
            )

        if (
            top_level_name in module_index
            or top_level_name in package_names
        ):
            candidates = package_files.get(top_level_name, [])
            return _Resolution(
                kind="unresolved",
                reason=(
                    f"Import starts in the repository namespace {top_level_name!r}, "
                    "but the requested module file was not found."
                ),
                candidates=tuple(candidates),
            )
        if top_level_name in sys.stdlib_module_names:
            return _Resolution(
                kind="standard_library",
                top_level_name=top_level_name,
            )
        return _Resolution(
            kind="likely_third_party",
            top_level_name=top_level_name,
        )

    @staticmethod
    def _sorted_components(components: Iterable[set[str]]) -> list[list[str]]:
        result = [sorted(component) for component in components]
        return sorted(result, key=lambda component: tuple(component))
