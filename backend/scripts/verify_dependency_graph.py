"""Build and display a dependency graph for the included sample repository."""

import sys
from pathlib import Path

BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]
FIXTURE_DIRECTORY = (
    BACKEND_DIRECTORY / "tests" / "fixtures" / "dependency_repository"
)
sys.path.insert(0, str(BACKEND_DIRECTORY))

from app.analyzers.python_analyzer import analyze_python_source  # noqa: E402
from app.services.dependency_service import DependencyService  # noqa: E402


def main() -> int:
    analyses = [
        analyze_python_source(
            source_path.relative_to(FIXTURE_DIRECTORY).as_posix(),
            source_path.read_text(encoding="utf-8"),
        )
        for source_path in sorted(FIXTURE_DIRECTORY.rglob("*.py"))
    ]
    result = DependencyService().build_graph(analyses)

    print("Graph nodes:")
    for node in result.nodes:
        entry_marker = " (entry point)" if node.is_entry_point else ""
        print(f"  - {node.path}{entry_marker} [{node.analysis_status}]")

    print("\nDirected edges (source imports target):")
    for edge in result.edges:
        print(f"  - {edge.source} -> {edge.target}")
        for occurrence in edge.imports:
            print(
                f"      {occurrence.import_type} at line {occurrence.line}: "
                f"{occurrence.module or '.'}"
                f"{'.' + occurrence.imported_name if occurrence.imported_name else ''}"
            )

    print("\nCircular dependency groups:")
    if result.circular_dependency_groups:
        for group in result.circular_dependency_groups:
            print(f"  - {', '.join(group)}")
    else:
        print("  - none")

    print("\nIncoming and outgoing dependency counts:")
    for metric in result.file_metrics:
        print(
            f"  - {metric.path}: incoming={metric.incoming_dependency_count}, "
            f"outgoing={metric.outgoing_dependency_count}"
        )

    print("\nMost imported files:")
    for path in result.most_imported_files:
        metric = next(item for item in result.file_metrics if item.path == path)
        print(f"  - {path}: {metric.incoming_dependency_count}")

    print("\nPageRank file importance (heuristic only):")
    for ranking in result.file_importance_rankings:
        print(f"  - #{ranking.rank} {ranking.path}: {ranking.score:.6f}")

    print("\nExternal imports:")
    if result.external_imports:
        for imported in result.external_imports:
            print(
                f"  - {imported.source_path}:{imported.line}: "
                f"{imported.module or imported.top_level_name} "
                f"[{imported.classification}]"
            )
    else:
        print("  - none")

    print("\nUnresolved imports:")
    if result.unresolved_imports:
        for imported in result.unresolved_imports:
            print(
                f"  - {imported.source_path}:{imported.line}: "
                f"{imported.module or '.'} "
                f"({imported.reason})"
            )
    else:
        print("  - none")

    print("\nAmbiguous imports:")
    if result.ambiguous_import_warnings:
        for imported in result.ambiguous_import_warnings:
            print(
                f"  - {imported.source_path}:{imported.line}: "
                f"{imported.module or '.'} ({imported.reason})"
            )
    else:
        print("  - none")

    print("\nGraph statistics:")
    for field_name, value in result.statistics.model_dump().items():
        print(f"  - {field_name}: {value}")
    if result.topological_order is not None:
        print(f"  - topological order: {', '.join(result.topological_order)}")
        print(
            "  - dependency-first order: "
            f"{', '.join(result.dependency_first_order or [])}"
        )
    else:
        print("  - topological ordering: unavailable (circular dependencies)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
