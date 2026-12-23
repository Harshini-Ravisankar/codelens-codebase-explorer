"""Extract Python syntax metadata without executing source code."""

import ast
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

from app.models.python_analysis import (
    ClassAnalysis,
    EntryPointAnalysis,
    FunctionAnalysis,
    FunctionCallAnalysis,
    FunctionParameter,
    ImportAnalysis,
    ModuleVariableAnalysis,
    PythonAnalysisStatistics,
    PythonFileAnalysis,
    SourceLocation,
)
from app.models.repository import RepositoryFile


@dataclass(frozen=True)
class PythonAnalyzerConfig:
    """Resource limits for one source file's syntax analysis."""

    max_source_bytes: int = 1_048_576
    max_source_lines: int = 20_000
    max_ast_nodes: int = 100_000

    def __post_init__(self) -> None:
        limits = (
            self.max_source_bytes,
            self.max_source_lines,
            self.max_ast_nodes,
        )
        if any(
            isinstance(limit, bool) or not isinstance(limit, int) or limit < 1
            for limit in limits
        ):
            raise ValueError("Python analyzer limits must be positive integers.")


class _AnalysisVisitor(ast.NodeVisitor):
    """Collect declarations and expressions while tracking lexical scopes."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.functions: list[FunctionAnalysis] = []
        self.classes: list[ClassAnalysis] = []
        self.imports: list[ImportAnalysis] = []
        self.module_variables: list[ModuleVariableAnalysis] = []
        self.calls: list[FunctionCallAnalysis] = []
        self.entry_points: list[EntryPointAnalysis] = []
        self.import_statement_count = 0
        self._scope: list[tuple[str, str]] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node, is_async=False)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node, is_async=True)

    def _visit_function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        *,
        is_async: bool,
    ) -> None:
        if self._scope and self._scope[-1][1] == "class":
            kind = "method"
        elif self._scope:
            kind = "nested_function"
        else:
            kind = "module_function"

        self.functions.append(
            FunctionAnalysis(
                kind=kind,
                name=node.name,
                qualified_name=self._qualify(node.name),
                is_async=is_async,
                parameters=self._parameters(node.args),
                return_annotation=self._node_text(node.returns),
                decorators=[
                    self._node_text(decorator) or ast.dump(decorator)
                    for decorator in node.decorator_list
                ],
                docstring=ast.get_docstring(node, clean=False),
                location=self._location(node),
            )
        )

        # Decorators, defaults, and annotations are written in the enclosing scope.
        for decorator in node.decorator_list:
            self.visit(decorator)
        self._visit_arguments_outer_scope(node.args)
        if node.returns is not None:
            self.visit(node.returns)

        self._scope.append((node.name, "function"))
        for statement in node.body:
            self.visit(statement)
        self._scope.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.classes.append(
            ClassAnalysis(
                name=node.name,
                qualified_name=self._qualify(node.name),
                bases=[
                    self._node_text(base) or ast.dump(base) for base in node.bases
                ],
                decorators=[
                    self._node_text(decorator) or ast.dump(decorator)
                    for decorator in node.decorator_list
                ],
                docstring=ast.get_docstring(node, clean=False),
                location=self._location(node),
            )
        )

        for decorator in node.decorator_list:
            self.visit(decorator)
        for base in node.bases:
            self.visit(base)
        for keyword in node.keywords:
            self.visit(keyword.value)

        self._scope.append((node.name, "class"))
        for statement in node.body:
            self.visit(statement)
        self._scope.pop()

    def visit_Import(self, node: ast.Import) -> None:
        self.import_statement_count += 1
        for alias in node.names:
            self.imports.append(
                ImportAnalysis(
                    kind="import",
                    module=alias.name,
                    alias=alias.asname,
                    relative_level=0,
                    scope=self._current_scope(),
                    location=self._location(node),
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.import_statement_count += 1
        for alias in node.names:
            self.imports.append(
                ImportAnalysis(
                    kind="from_import",
                    module=node.module,
                    imported_name=alias.name,
                    alias=alias.asname,
                    relative_level=node.level,
                    scope=self._current_scope(),
                    location=self._location(node),
                )
            )

    def visit_Assign(self, node: ast.Assign) -> None:
        if not self._scope:
            value = self._node_text(node.value)
            for target in node.targets:
                self._record_module_targets(target, annotation=None, value=value, node=node)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if not self._scope:
            value = self._node_text(node.value)
            self._record_module_targets(
                node.target,
                annotation=self._node_text(node.annotation),
                value=value,
                node=node,
            )
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if not self._scope:
            self._record_module_targets(
                node.target,
                annotation=None,
                value=self._node_text(node.value),
                node=node,
            )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        self.calls.append(
            FunctionCallAnalysis(
                expression=self._node_text(node.func),
                enclosing_scope=self._current_scope(),
                location=self._location(node),
            )
        )
        self.generic_visit(node)

    def visit_If(self, node: ast.If) -> None:
        if self._is_main_guard(node.test):
            self.entry_points.append(
                EntryPointAnalysis(
                    enclosing_scope=self._current_scope(),
                    location=self._location(node),
                )
            )
        self.generic_visit(node)

    def _visit_arguments_outer_scope(self, arguments: ast.arguments) -> None:
        for default in arguments.defaults:
            self.visit(default)
        for default in arguments.kw_defaults:
            if default is not None:
                self.visit(default)
        for argument in (
            *arguments.posonlyargs,
            *arguments.args,
            *arguments.kwonlyargs,
        ):
            if argument.annotation is not None:
                self.visit(argument.annotation)
        if arguments.vararg and arguments.vararg.annotation:
            self.visit(arguments.vararg.annotation)
        if arguments.kwarg and arguments.kwarg.annotation:
            self.visit(arguments.kwarg.annotation)

    def _parameters(self, arguments: ast.arguments) -> list[FunctionParameter]:
        positional = [*arguments.posonlyargs, *arguments.args]
        default_offset = len(positional) - len(arguments.defaults)
        parameters: list[FunctionParameter] = []

        for index, argument in enumerate(arguments.posonlyargs):
            default_index = index - default_offset
            parameters.append(
                self._parameter(
                    argument,
                    "positional_only",
                    arguments.defaults[default_index]
                    if default_index >= 0
                    else None,
                )
            )

        positional_offset = len(arguments.posonlyargs)
        for index, argument in enumerate(arguments.args):
            default_index = positional_offset + index - default_offset
            parameters.append(
                self._parameter(
                    argument,
                    "positional_or_keyword",
                    arguments.defaults[default_index]
                    if default_index >= 0
                    else None,
                )
            )

        if arguments.vararg is not None:
            parameters.append(
                self._parameter(arguments.vararg, "var_positional", None)
            )

        for argument, default in zip(
            arguments.kwonlyargs,
            arguments.kw_defaults,
            strict=True,
        ):
            parameters.append(
                self._parameter(argument, "keyword_only", default)
            )

        if arguments.kwarg is not None:
            parameters.append(
                self._parameter(arguments.kwarg, "var_keyword", None)
            )
        return parameters

    def _parameter(
        self,
        argument: ast.arg,
        kind: Literal[
            "positional_only",
            "positional_or_keyword",
            "keyword_only",
            "var_positional",
            "var_keyword",
        ],
        default: ast.expr | None,
    ) -> FunctionParameter:
        return FunctionParameter(
            name=argument.arg,
            kind=kind,
            annotation=self._node_text(argument.annotation),
            default=self._node_text(default),
        )

    def _record_module_targets(
        self,
        target: ast.expr,
        *,
        annotation: str | None,
        value: str | None,
        node: ast.AST,
    ) -> None:
        if isinstance(target, ast.Name):
            self.module_variables.append(
                ModuleVariableAnalysis(
                    name=target.id,
                    annotation=annotation,
                    value=value,
                    location=self._location(node),
                )
            )
        elif isinstance(target, (ast.Tuple, ast.List)):
            for item in target.elts:
                self._record_module_targets(
                    item,
                    annotation=annotation,
                    value=value,
                    node=node,
                )
        elif isinstance(target, ast.Starred):
            self._record_module_targets(
                target.value,
                annotation=annotation,
                value=value,
                node=node,
            )

    def _qualify(self, name: str) -> str:
        parent = ".".join(scope_name for scope_name, _ in self._scope)
        return f"{parent}.{name}" if parent else name

    def _current_scope(self) -> str:
        return ".".join(scope_name for scope_name, _ in self._scope) or "<module>"

    def _node_text(self, node: ast.AST | None) -> str | None:
        if node is None:
            return None
        source_text = ast.get_source_segment(self.source, node)
        if source_text is not None:
            return source_text
        try:
            return ast.unparse(node)
        except (RecursionError, ValueError):
            return None

    @staticmethod
    def _location(node: ast.AST) -> SourceLocation:
        start_line = getattr(node, "lineno", 1)
        return SourceLocation(
            start_line=start_line,
            end_line=getattr(node, "end_lineno", start_line),
        )

    @staticmethod
    def _is_main_guard(test: ast.expr) -> bool:
        if not isinstance(test, ast.Compare) or len(test.ops) != 1:
            return False
        if not isinstance(test.ops[0], ast.Eq) or len(test.comparators) != 1:
            return False
        left, right = test.left, test.comparators[0]
        return (
            isinstance(left, ast.Name)
            and left.id == "__name__"
            and isinstance(right, ast.Constant)
            and right.value == "__main__"
        ) or (
            isinstance(right, ast.Name)
            and right.id == "__name__"
            and isinstance(left, ast.Constant)
            and left.value == "__main__"
        )


def analyze_python_source(
    relative_path: str,
    source_content: str,
    *,
    config: PythonAnalyzerConfig | None = None,
) -> PythonFileAnalysis:
    """Analyze Python syntax for a repository-relative path without execution."""

    settings = config or PythonAnalyzerConfig()
    line_count = len(source_content.splitlines())
    base = {
        "relative_path": relative_path,
        "statistics": PythonAnalysisStatistics(source_line_count=line_count),
    }

    if not _is_safe_repository_path(relative_path):
        return PythonFileAnalysis(
            **base,
            status="invalid",
            warnings=["File path must be a safe repository-relative path."],
        )
    if PurePosixPath(relative_path).suffix.casefold() != ".py":
        return PythonFileAnalysis(
            **base,
            status="unsupported",
            warnings=["Only Python source files with a .py extension are supported."],
        )

    try:
        source_size = len(source_content.encode("utf-8"))
    except UnicodeEncodeError:
        return PythonFileAnalysis(
            **base,
            status="invalid",
            warnings=["Source content is not valid UTF-8 text."],
        )

    if source_size > settings.max_source_bytes:
        return PythonFileAnalysis(
            **base,
            status="limit_exceeded",
            warnings=[
                f"Source exceeds the {settings.max_source_bytes}-byte analysis limit."
            ],
        )
    if line_count > settings.max_source_lines:
        return PythonFileAnalysis(
            **base,
            status="limit_exceeded",
            warnings=[
                f"Source exceeds the {settings.max_source_lines}-line analysis limit."
            ],
        )

    try:
        tree = ast.parse(source_content, filename=relative_path)
    except SyntaxError as error:
        location = f" at line {error.lineno}" if error.lineno is not None else ""
        message = error.msg or "invalid Python syntax"
        return PythonFileAnalysis(
            **base,
            status="invalid",
            warnings=[f"Python syntax error{location}: {message}."],
        )
    except (RecursionError, ValueError):
        return PythonFileAnalysis(
            **base,
            status="invalid",
            warnings=["Python parser could not process this source file."],
        )

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > settings.max_ast_nodes:
        return PythonFileAnalysis(
            **base,
            status="limit_exceeded",
            warnings=[
                f"Syntax tree exceeds the {settings.max_ast_nodes}-node analysis limit."
            ],
        )

    visitor = _AnalysisVisitor(source_content)
    try:
        visitor.visit(tree)
    except (RecursionError, ValueError):
        return PythonFileAnalysis(
            **base,
            status="limit_exceeded",
            warnings=["Syntax tree nesting exceeds the analyzer's safe traversal depth."],
        )

    function_count = sum(
        function.kind != "method" for function in visitor.functions
    )
    statistics = PythonAnalysisStatistics(
        function_count=function_count,
        method_count=sum(
            function.kind == "method" for function in visitor.functions
        ),
        class_count=len(visitor.classes),
        import_count=visitor.import_statement_count,
        module_variable_count=len(visitor.module_variables),
        function_call_count=len(visitor.calls),
        async_function_count=sum(
            function.is_async for function in visitor.functions
        ),
        nested_function_count=sum(
            function.kind == "nested_function" for function in visitor.functions
        ),
        import_alias_count=len(visitor.imports),
        source_line_count=line_count,
    )
    return PythonFileAnalysis(
        relative_path=relative_path,
        status="analyzed",
        functions=visitor.functions,
        classes=visitor.classes,
        imports=visitor.imports,
        module_variables=visitor.module_variables,
        calls=visitor.calls,
        entry_points=visitor.entry_points,
        statistics=statistics,
    )


def analyze_repository_file(
    repository_file: RepositoryFile,
    *,
    config: PythonAnalyzerConfig | None = None,
) -> PythonFileAnalysis:
    """Analyze the path and text content from the existing ingestion model."""

    return analyze_python_source(
        repository_file.relative_path,
        repository_file.content,
        config=config,
    )


def _is_safe_repository_path(relative_path: str) -> bool:
    if (
        not relative_path
        or len(relative_path) > 4096
        or relative_path.startswith("/")
        or "\\" in relative_path
        or ":" in relative_path.split("/", maxsplit=1)[0]
        or any(ord(character) < 32 or ord(character) == 127 for character in relative_path)
    ):
        return False
    return all(
        part not in {"", ".", ".."}
        for part in relative_path.split("/")
    )
