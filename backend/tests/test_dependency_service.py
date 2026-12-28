"""Tests for deterministic Python import resolution and graph algorithms."""

import json

import networkx as nx
import pytest

from app.analyzers.python_analyzer import analyze_python_source
from app.models.dependency_graph import DependencyGraphResult
from app.models.python_analysis import PythonFileAnalysis
from app.services.dependency_service import DependencyService


def build_graph(sources: dict[str, str]) -> DependencyGraphResult:
    analyses = [
        analyze_python_source(path, source)
        for path, source in sources.items()
    ]
    return DependencyService().build_graph(analyses)


def edge_pairs(result: DependencyGraphResult) -> set[tuple[str, str]]:
    return {(edge.source, edge.target) for edge in result.edges}


def metric_for(result: DependencyGraphResult, path: str):
    return next(metric for metric in result.file_metrics if metric.path == path)


def test_empty_repository_has_empty_deterministic_results() -> None:
    result = DependencyService().build_graph([])

    assert result.nodes == []
    assert result.edges == []
    assert result.topological_order == []
    assert result.dependency_first_order == []
    assert result.strongly_connected_components == []
    assert result.weakly_connected_components == []
    assert result.statistics.node_count == 0
    assert result.statistics.pagerank_converged is True


def test_single_file_is_a_node_and_isolated() -> None:
    result = build_graph({"main.py": "def run():\n    pass\n"})

    assert [node.path for node in result.nodes] == ["main.py"]
    assert result.edges == []
    assert metric_for(result, "main.py").is_isolated is True
    assert result.file_importance_rankings[0].path == "main.py"
    assert result.statistics.isolated_file_count == 1


def test_linear_chain_has_correct_edge_direction_and_dependency_order() -> None:
    result = build_graph(
        {
            "app.py": "import service\n",
            "service.py": "import storage\n",
            "storage.py": "VALUE = 1\n",
        }
    )

    assert edge_pairs(result) == {
        ("app.py", "service.py"),
        ("service.py", "storage.py"),
    }
    assert result.topological_order == ["app.py", "service.py", "storage.py"]
    assert result.dependency_first_order == [
        "storage.py",
        "service.py",
        "app.py",
    ]
    assert metric_for(result, "app.py").outgoing_dependency_count == 1
    assert metric_for(result, "app.py").incoming_dependency_count == 0
    assert metric_for(result, "service.py").incoming_dependency_count == 1
    assert metric_for(result, "service.py").outgoing_dependency_count == 1
    assert metric_for(result, "storage.py").incoming_dependency_count == 1


def test_branching_dependencies_are_deterministic() -> None:
    result = build_graph(
        {
            "app.py": "import left\nimport right\n",
            "left.py": "import common\n",
            "right.py": "import common\n",
            "common.py": "VALUE = 1\n",
        }
    )

    assert edge_pairs(result) == {
        ("app.py", "left.py"),
        ("app.py", "right.py"),
        ("left.py", "common.py"),
        ("right.py", "common.py"),
    }
    assert result.most_imported_files[0] == "common.py"
    assert result.statistics.edge_count == 4
    assert result.weakly_connected_components == [
        ["app.py", "common.py", "left.py", "right.py"]
    ]


def test_disconnected_files_remain_nodes_and_components() -> None:
    result = build_graph(
        {
            "app.py": "import helper\n",
            "helper.py": "VALUE = 1\n",
            "independent.py": "VALUE = 2\n",
        }
    )

    assert [node.path for node in result.nodes] == [
        "app.py",
        "helper.py",
        "independent.py",
    ]
    assert result.weakly_connected_components == [
        ["app.py", "helper.py"],
        ["independent.py"],
    ]
    assert metric_for(result, "independent.py").is_isolated is True


@pytest.mark.parametrize(
    "sources",
    [
        {
            "a.py": "import b\n",
            "b.py": "import a\n",
        },
        {
            "a.py": "import b\n",
            "b.py": "import c\n",
            "c.py": "import a\n",
        },
    ],
)
def test_detects_circular_dependency_groups(sources: dict[str, str]) -> None:
    result = build_graph(sources)

    assert result.circular_dependency_groups == [
        sorted(sources)
    ]
    assert result.topological_order is None
    assert result.dependency_first_order is None
    assert result.statistics.circular_dependency_group_count == 1
    assert any("Topological ordering is unavailable" in item.message for item in result.analysis_warnings)


def test_detects_self_loop_as_a_circular_dependency() -> None:
    result = build_graph({"self_import.py": "import self_import\n"})

    assert edge_pairs(result) == {("self_import.py", "self_import.py")}
    assert result.circular_dependency_groups == [["self_import.py"]]
    assert metric_for(result, "self_import.py").is_isolated is False


def test_absolute_imports_aliases_and_package_initializers_resolve() -> None:
    result = build_graph(
        {
            "app.py": "import package as pkg\nfrom package import helper as run_helper\n",
            "package/__init__.py": "from .helper import help_me\n",
            "package/helper.py": "def helper():\n    pass\n",
        }
    )

    assert edge_pairs(result) == {
        ("app.py", "package/__init__.py"),
        ("app.py", "package/helper.py"),
        ("package/__init__.py", "package/helper.py"),
    }
    assert result.external_imports == []
    assert result.unresolved_imports == []


def test_relative_imports_resolve_from_package_and_parent_packages() -> None:
    result = build_graph(
        {
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "",
            "pkg/sub/module.py": (
                "from . import sibling\n"
                "from .. import common\n"
                "from ..common import shared as shared_value\n"
            ),
            "pkg/sub/sibling.py": "",
            "pkg/common.py": "shared = 1\n",
        }
    )

    assert edge_pairs(result) == {
        ("pkg/sub/module.py", "pkg/sub/sibling.py"),
        ("pkg/sub/module.py", "pkg/common.py"),
    }
    assert result.unresolved_imports == []


def test_from_import_of_internal_symbol_points_to_defining_file() -> None:
    result = build_graph(
        {
            "consumer.py": "from package import run as start\n",
            "package/__init__.py": "def run():\n    pass\n",
        }
    )

    edge = result.edges[0]
    assert (edge.source, edge.target) == ("consumer.py", "package/__init__.py")
    assert edge.imports[0].alias == "start"
    assert edge.imports[0].imported_name == "run"


def test_src_layout_imports_resolve_to_python_files() -> None:
    result = build_graph(
        {
            "src/app/main.py": "from app.services import worker\n",
            "src/app/services/__init__.py": "",
            "src/app/services/worker.py": "def work():\n    pass\n",
        }
    )

    assert edge_pairs(result) == {
        ("src/app/main.py", "src/app/services/worker.py")
    }


def test_same_basename_in_separate_packages_resolves_without_collisions() -> None:
    result = build_graph(
        {
            "consumer.py": "import one.utils\nimport two.utils\n",
            "one/__init__.py": "",
            "one/utils.py": "",
            "two/__init__.py": "",
            "two/utils.py": "",
        }
    )

    assert edge_pairs(result) == {
        ("consumer.py", "one/utils.py"),
        ("consumer.py", "two/utils.py"),
    }


def test_duplicate_module_paths_are_reported_as_ambiguous() -> None:
    result = build_graph(
        {
            "consumer.py": "import package\n",
            "package.py": "",
            "package/__init__.py": "",
        }
    )

    assert result.edges == []
    assert len(result.ambiguous_import_warnings) == 1
    assert result.ambiguous_import_warnings[0].candidate_paths == [
        "package.py",
        "package/__init__.py",
    ]


def test_from_import_that_could_be_symbol_or_submodule_is_ambiguous() -> None:
    result = build_graph(
        {
            "consumer.py": "from package import item\n",
            "package/__init__.py": "item = 1\n",
            "package/item.py": "",
        }
    )

    assert result.edges == []
    assert len(result.ambiguous_import_warnings) == 1
    warning = result.ambiguous_import_warnings[0]
    assert warning.candidate_paths == [
        "package/__init__.py",
        "package/item.py",
    ]
    assert "both a submodule and an exported symbol" in warning.reason


def test_unresolved_relative_and_repository_namespace_imports_are_reported() -> None:
    result = build_graph(
        {
            "pkg/module.py": (
                "from ....outside import name\n"
                "import pkg.missing\n"
            ),
            "pkg/__init__.py": "",
        }
    )

    assert len(result.unresolved_imports) == 2
    assert any(
        "package root" in item.reason for item in result.unresolved_imports
    )
    assert any(
        "repository namespace" in item.reason
        for item in result.unresolved_imports
    )


def test_imports_are_classified_as_standard_library_or_likely_third_party() -> None:
    result = build_graph(
        {
            "main.py": "import os\nfrom pathlib import Path\nimport requests as http\n",
        }
    )

    assert {
        (item.top_level_name, item.classification, item.alias)
        for item in result.external_imports
    } == {
        ("os", "standard_library", None),
        ("pathlib", "standard_library", None),
        ("requests", "likely_third_party", "http"),
    }


def test_duplicate_import_occurrences_share_one_edge_and_keep_metadata() -> None:
    result = build_graph(
        {
            "main.py": "import helper\nimport helper as h\n",
            "helper.py": "",
        }
    )

    assert len(result.edges) == 1
    assert len(result.edges[0].imports) == 2
    assert [item.line for item in result.edges[0].imports] == [1, 2]
    assert result.edges[0].imports[1].alias == "h"
    assert result.statistics.edge_count == 1
    assert result.statistics.internal_import_occurrence_count == 2


def test_incoming_outgoing_counts_and_entry_point_indicators() -> None:
    result = build_graph(
        {
            "main.py": "import service\nif __name__ == '__main__':\n    pass\n",
            "other.py": "import service\n",
            "service.py": "",
        }
    )

    assert metric_for(result, "service.py").incoming_dependency_count == 2
    assert metric_for(result, "service.py").outgoing_dependency_count == 0
    assert metric_for(result, "main.py").outgoing_dependency_count == 1
    assert metric_for(result, "main.py").is_entry_point is True
    assert metric_for(result, "other.py").is_entry_point is False


def test_internal_import_from_src_layout_and_relative_alias_are_json_serializable() -> None:
    result = build_graph(
        {
            "src/project/__init__.py": "",
            "src/project/api.py": "from . import models as data\n",
            "src/project/models.py": "class Model:\n    pass\n",
        }
    )

    decoded = json.loads(result.model_dump_json())
    assert decoded["edges"][0]["source"] == "src/project/api.py"
    assert decoded["edges"][0]["imports"][0]["alias"] == "data"


def test_invalid_ast_file_is_kept_as_node_and_warnings_are_propagated() -> None:
    invalid = analyze_python_source("broken.py", "def unfinished(:\n")
    result = DependencyService().build_graph([invalid])

    assert result.nodes[0].path == "broken.py"
    assert result.nodes[0].analysis_status == "invalid"
    assert result.analysis_warnings[0].path == "broken.py"
    assert result.statistics.node_count == 1


def test_unsupported_non_python_analysis_is_skipped_with_warning() -> None:
    unsupported = analyze_python_source("README.md", "not Python")
    result = DependencyService().build_graph([unsupported])

    assert result.nodes == []
    assert result.analysis_warnings[0].path == "README.md"
    assert result.statistics.node_count == 0


def test_page_rank_failure_is_reported_without_failing_graph_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_pagerank(*args, **kwargs):
        return {}, False

    monkeypatch.setattr(
        DependencyService,
        "lightweight_pagerank",
        fail_pagerank,
    )
    result = build_graph({"a.py": "import b\n", "b.py": ""})

    assert result.statistics.pagerank_converged is False
    assert result.file_importance_rankings == []
    assert all(metric.pagerank is None for metric in result.file_metrics)
    assert any("PageRank did not converge" in item.message for item in result.analysis_warnings)


def test_duplicate_repository_paths_are_rejected() -> None:
    analysis = analyze_python_source("same.py", "")

    with pytest.raises(ValueError, match="Duplicate repository file path"):
        DependencyService().build_graph([analysis, analysis])


def test_lightweight_pagerank_empty_graph() -> None:
    graph = nx.DiGraph()

    scores, converged = DependencyService.lightweight_pagerank(graph)

    assert scores == {}
    assert converged is True


def test_lightweight_pagerank_single_node_graph() -> None:
    graph = nx.DiGraph()
    graph.add_node("main.py")

    scores, converged = DependencyService.lightweight_pagerank(graph)

    assert scores == {"main.py": 1.0}
    assert converged is True


def test_lightweight_pagerank_two_node_linear_chain() -> None:
    graph = nx.DiGraph()
    graph.add_edge("app.py", "service.py")

    scores, converged = DependencyService.lightweight_pagerank(graph)

    # Independently solved equations for alpha=0.85:
    # app = 0.075 + 0.425 * service
    # service = 0.075 + 0.425 * service + 0.85 * app
    assert scores["app.py"] == pytest.approx(0.3508771929824561)
    assert scores["service.py"] == pytest.approx(0.6491228070175439)
    assert sum(scores.values()) == pytest.approx(1.0)
    assert converged is True


def test_lightweight_pagerank_symmetric_circle() -> None:
    graph = nx.DiGraph()
    graph.add_edges_from([("a.py", "b.py"), ("b.py", "a.py")])

    scores, converged = DependencyService.lightweight_pagerank(graph)

    assert scores == pytest.approx({"a.py": 0.5, "b.py": 0.5})
    assert converged is True


def test_lightweight_pagerank_disconnected_graph() -> None:
    graph = nx.DiGraph()
    graph.add_edges_from([("app.py", "helper.py")])
    graph.add_node("independent.py")

    scores, converged = DependencyService.lightweight_pagerank(graph)

    assert set(scores) == {"app.py", "helper.py", "independent.py"}
    assert sum(scores.values()) == pytest.approx(1.0)
    assert converged is True


def test_lightweight_pagerank_dangling_nodes_receive_and_redistribute_rank() -> None:
    graph = nx.DiGraph()
    graph.add_edge("entry.py", "leaf.py")

    scores, converged = DependencyService.lightweight_pagerank(graph)

    assert scores["leaf.py"] > scores["entry.py"]
    assert sum(scores.values()) == pytest.approx(1.0)
    assert converged is True


def test_lightweight_pagerank_self_loop_normalizes_scores() -> None:
    graph = nx.DiGraph()
    graph.add_edge("self.py", "self.py")

    scores, converged = DependencyService.lightweight_pagerank(graph)

    assert scores == {"self.py": 1.0}
    assert converged is True


def test_lightweight_pagerank_deterministic_ordering() -> None:
    graph = nx.DiGraph()
    graph.add_edges_from(
        [
            ("b.py", "d.py"),
            ("a.py", "c.py"),
            ("c.py", "d.py"),
        ]
    )

    first_scores, first_converged = DependencyService.lightweight_pagerank(graph)
    second_scores, second_converged = DependencyService.lightweight_pagerank(graph)

    assert first_scores == second_scores
    assert first_converged is True
    assert second_converged is True


def test_lightweight_pagerank_reports_iteration_limit_without_scores() -> None:
    graph = nx.DiGraph()
    graph.add_edge("app.py", "service.py")

    scores, converged = DependencyService.lightweight_pagerank(
        graph,
        max_iterations=1,
        tolerance=1e-12,
    )

    assert scores == {}
    assert converged is False
