"""Typed request and response models for unified repository analysis."""

from pydantic import BaseModel, ConfigDict, Field

from app.models.dependency_graph import (
    DependencyGraphResult,
    DependencyAnalysisWarning,
    ExternalImport,
    UnresolvedImport,
    AmbiguousImportWarning,
    FileImportanceRanking,
)
from app.models.python_analysis import PythonFileAnalysis


class AnalysisRequest(BaseModel):
    """Request for static analysis of one public GitHub repository."""

    model_config = ConfigDict(extra="forbid")

    repository_url: str = Field(min_length=1, max_length=2048)


class AnalysisCoverage(BaseModel):
    """Counts describing how much of a retrieved snapshot was analyzed."""

    retrieved_file_count: int = Field(ge=0)
    python_candidate_count: int = Field(ge=0)
    analyzed_python_file_count: int = Field(ge=0)
    skipped_file_count: int = Field(ge=0)
    failed_file_count: int = Field(ge=0)


class UnifiedAnalysisResult(BaseModel):
    """JSON-serializable repository-level static analysis result."""

    model_config = ConfigDict(extra="forbid")

    repository_owner: str
    repository_name: str
    repository_description: str | None = None
    repository_url: str
    default_branch: str
    commit_sha: str
    retrieved_file_count: int = Field(ge=0)
    analyzed_python_file_count: int = Field(ge=0)
    skipped_file_count: int = Field(ge=0)
    failed_file_count: int = Field(ge=0)
    total_source_lines: int = Field(ge=0)
    function_count: int = Field(ge=0)
    method_count: int = Field(ge=0)
    class_count: int = Field(ge=0)
    import_count: int = Field(ge=0)
    entry_point_files: list[str] = Field(default_factory=list)
    file_analyses: list[PythonFileAnalysis] = Field(default_factory=list)
    dependency_graph: DependencyGraphResult
    circular_dependency_groups: list[list[str]] = Field(default_factory=list)
    pagerank_importance_rankings: list[FileImportanceRanking] = Field(
        default_factory=list
    )
    external_imports: list[ExternalImport] = Field(default_factory=list)
    unresolved_imports: list[UnresolvedImport] = Field(default_factory=list)
    ambiguous_import_warnings: list[AmbiguousImportWarning] = Field(
        default_factory=list
    )
    analysis_warnings: list[DependencyAnalysisWarning] = Field(default_factory=list)
    coverage: AnalysisCoverage


class AnalysisErrorResponse(BaseModel):
    """Stable API error envelope."""

    error: dict[str, object]
