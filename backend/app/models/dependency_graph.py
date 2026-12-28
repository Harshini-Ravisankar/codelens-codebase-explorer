"""Typed, JSON-serializable results from repository dependency analysis."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GraphNode(BaseModel):
    """A Python source file included in the repository graph."""

    path: str
    analysis_status: Literal[
        "analyzed",
        "unsupported",
        "invalid",
        "limit_exceeded",
    ]
    is_entry_point: bool


class ImportOccurrence(BaseModel):
    """One AST import alias contributing to an internal graph edge."""

    source_path: str
    line: int = Field(ge=1)
    import_type: Literal["import", "from_import"]
    module: str | None = None
    imported_name: str | None = None
    alias: str | None = None
    relative_level: int = Field(ge=0)


class DependencyEdge(BaseModel):
    """A deduplicated directed file edge with all import occurrences retained."""

    source: str
    target: str
    imports: list[ImportOccurrence]


class FileDependencyMetrics(BaseModel):
    """Unique incoming/outgoing file dependencies and PageRank estimate."""

    path: str
    incoming_dependency_count: int = Field(ge=0)
    outgoing_dependency_count: int = Field(ge=0)
    is_isolated: bool
    is_entry_point: bool
    pagerank: float | None = Field(default=None, ge=0.0)


class FileImportanceRanking(BaseModel):
    """A heuristic PageRank ranking, not a definitive architecture score."""

    path: str
    score: float = Field(ge=0.0)
    rank: int = Field(ge=1)


class ExternalImport(BaseModel):
    """An import classified as standard library or likely third-party."""

    source_path: str
    line: int = Field(ge=1)
    import_type: Literal["import", "from_import"]
    module: str | None = None
    imported_name: str | None = None
    alias: str | None = None
    relative_level: int = Field(ge=0)
    classification: Literal["standard_library", "likely_third_party"]
    top_level_name: str


class UnresolvedImport(BaseModel):
    """An import whose internal target could not be located confidently."""

    source_path: str
    line: int = Field(ge=1)
    import_type: Literal["import", "from_import"]
    module: str | None = None
    imported_name: str | None = None
    alias: str | None = None
    relative_level: int = Field(ge=0)
    reason: str


class AmbiguousImportWarning(BaseModel):
    """An import with multiple plausible internal interpretations."""

    source_path: str
    line: int = Field(ge=1)
    import_type: Literal["import", "from_import"]
    module: str | None = None
    imported_name: str | None = None
    alias: str | None = None
    relative_level: int = Field(ge=0)
    reason: str
    candidate_paths: list[str]


class DependencyAnalysisWarning(BaseModel):
    """A warning carried forward from an individual Python AST result."""

    path: str
    message: str


class DependencyGraphStatistics(BaseModel):
    """Repository-level graph sizes, components, and algorithm status."""

    node_count: int = Field(ge=0)
    edge_count: int = Field(ge=0)
    internal_import_occurrence_count: int = Field(ge=0)
    external_import_count: int = Field(ge=0)
    unresolved_import_count: int = Field(ge=0)
    ambiguous_import_count: int = Field(ge=0)
    strongly_connected_component_count: int = Field(ge=0)
    circular_dependency_group_count: int = Field(ge=0)
    weakly_connected_component_count: int = Field(ge=0)
    isolated_file_count: int = Field(ge=0)
    pagerank_converged: bool


class DependencyGraphResult(BaseModel):
    """Deterministic graph structure, import resolution, and graph metrics."""

    model_config = ConfigDict(extra="forbid")

    nodes: list[GraphNode]
    edges: list[DependencyEdge]
    file_metrics: list[FileDependencyMetrics]
    statistics: DependencyGraphStatistics
    strongly_connected_components: list[list[str]]
    circular_dependency_groups: list[list[str]]
    weakly_connected_components: list[list[str]]
    external_imports: list[ExternalImport]
    unresolved_imports: list[UnresolvedImport]
    ambiguous_import_warnings: list[AmbiguousImportWarning]
    topological_order: list[str] | None
    dependency_first_order: list[str] | None
    most_imported_files: list[str]
    file_importance_rankings: list[FileImportanceRanking]
    analysis_warnings: list[DependencyAnalysisWarning]
