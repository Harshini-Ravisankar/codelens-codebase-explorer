"""Structured results from static Python source analysis."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SourceLocation(BaseModel):
    """Inclusive source line range for a syntax node."""

    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class FunctionParameter(BaseModel):
    """One syntactic function parameter and its optional source annotations."""

    name: str
    kind: Literal[
        "positional_only",
        "positional_or_keyword",
        "keyword_only",
        "var_positional",
        "var_keyword",
    ]
    annotation: str | None = None
    default: str | None = None


class FunctionAnalysis(BaseModel):
    """A function, method, or nested function found in the module."""

    kind: Literal["module_function", "method", "nested_function"]
    name: str
    qualified_name: str
    is_async: bool
    parameters: list[FunctionParameter]
    return_annotation: str | None = None
    decorators: list[str]
    docstring: str | None = None
    location: SourceLocation


class ClassAnalysis(BaseModel):
    """A class declaration and its immediate syntactic metadata."""

    name: str
    qualified_name: str
    bases: list[str]
    decorators: list[str]
    docstring: str | None = None
    location: SourceLocation


class ImportAnalysis(BaseModel):
    """Raw import syntax preserved for later dependency graph processing."""

    kind: Literal["import", "from_import"]
    module: str | None = None
    imported_name: str | None = None
    alias: str | None = None
    relative_level: int = Field(ge=0)
    scope: str
    location: SourceLocation


class ModuleVariableAnalysis(BaseModel):
    """A module-scope assignment target, without evaluating its value."""

    name: str
    annotation: str | None = None
    value: str | None = None
    location: SourceLocation


class FunctionCallAnalysis(BaseModel):
    """A syntactic call expression; it is not a resolved runtime call edge."""

    expression: str
    enclosing_scope: str
    location: SourceLocation


class EntryPointAnalysis(BaseModel):
    """A syntactic ``if __name__ == "__main__"`` guard."""

    enclosing_scope: str
    location: SourceLocation


class PythonAnalysisStatistics(BaseModel):
    """Deterministic counts of declarations and expressions in the module."""

    function_count: int = Field(default=0, ge=0)
    method_count: int = Field(default=0, ge=0)
    class_count: int = Field(default=0, ge=0)
    import_count: int = Field(default=0, ge=0)
    module_variable_count: int = Field(default=0, ge=0)
    function_call_count: int = Field(default=0, ge=0)
    async_function_count: int = Field(default=0, ge=0)
    nested_function_count: int = Field(default=0, ge=0)
    import_alias_count: int = Field(default=0, ge=0)
    source_line_count: int = Field(default=0, ge=0)


class PythonFileAnalysis(BaseModel):
    """JSON-serializable static analysis result for one repository file."""

    model_config = ConfigDict(extra="forbid")

    relative_path: str
    status: Literal["analyzed", "unsupported", "invalid", "limit_exceeded"]
    functions: list[FunctionAnalysis] = Field(default_factory=list)
    classes: list[ClassAnalysis] = Field(default_factory=list)
    imports: list[ImportAnalysis] = Field(default_factory=list)
    module_variables: list[ModuleVariableAnalysis] = Field(default_factory=list)
    calls: list[FunctionCallAnalysis] = Field(default_factory=list)
    entry_points: list[EntryPointAnalysis] = Field(default_factory=list)
    statistics: PythonAnalysisStatistics
    warnings: list[str] = Field(default_factory=list)
