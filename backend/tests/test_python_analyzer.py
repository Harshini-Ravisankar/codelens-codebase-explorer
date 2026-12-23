"""Deterministic tests for static Python AST analysis."""

import json

import pytest

from app.analyzers.python_analyzer import (
    PythonAnalyzerConfig,
    analyze_python_source,
    analyze_repository_file,
)
from app.models.python_analysis import FunctionAnalysis, PythonFileAnalysis
from app.models.repository import RepositoryFile


def find_function(
    result: PythonFileAnalysis,
    qualified_name: str,
) -> FunctionAnalysis:
    return next(
        function
        for function in result.functions
        if function.qualified_name == qualified_name
    )


def test_extracts_simple_functions_and_source_lines() -> None:
    source = (
        '"""Module docs."""\n'
        "\n"
        "def greet(name: str) -> str:\n"
        '    """Return a greeting."""\n'
        '    return "Hello, " + name\n'
    )

    result = analyze_python_source("src/greetings.py", source)

    assert result.status == "analyzed"
    assert len(result.functions) == 1
    function = result.functions[0]
    assert function.kind == "module_function"
    assert function.qualified_name == "greet"
    assert function.parameters[0].annotation == "str"
    assert function.return_annotation == "str"
    assert function.docstring == "Return a greeting."
    assert (function.location.start_line, function.location.end_line) == (3, 5)
    assert result.statistics.function_count == 1
    assert result.statistics.source_line_count == 5


def test_extracts_async_function_definitions() -> None:
    result = analyze_python_source("async_api.py", "async def fetch() -> None:\n    return None\n")

    function = result.functions[0]
    assert function.is_async is True
    assert function.qualified_name == "fetch"
    assert result.statistics.async_function_count == 1


def test_distinguishes_methods_nested_functions_and_nested_classes() -> None:
    source = (
        "def outer():\n"
        "    def repeated():\n"
        "        return 1\n"
        "    class Inner:\n"
        "        def repeated(self):\n"
        "            def deeper():\n"
        "                return 2\n"
        "            return deeper()\n"
        "    return Inner()\n"
    )

    result = analyze_python_source("nested.py", source)

    assert {
        function.qualified_name: function.kind for function in result.functions
    } == {
        "outer": "module_function",
        "outer.repeated": "nested_function",
        "outer.Inner.repeated": "method",
        "outer.Inner.repeated.deeper": "nested_function",
    }
    assert [item.qualified_name for item in result.classes] == ["outer.Inner"]
    assert result.statistics.function_count == 3
    assert result.statistics.method_count == 1
    assert result.statistics.nested_function_count == 2


def test_duplicate_function_names_keep_distinct_qualified_names() -> None:
    source = (
        "def first():\n"
        "    def run():\n"
        "        pass\n"
        "def second():\n"
        "    def run():\n"
        "        pass\n"
    )

    result = analyze_python_source("duplicates.py", source)

    assert {function.qualified_name for function in result.functions} == {
        "first",
        "first.run",
        "second",
        "second.run",
    }


def test_classes_include_inheritance_decorators_docstrings_and_methods() -> None:
    source = (
        "class Child(Base, package.Mixin):\n"
        '    """A child class."""\n'
        "    @classmethod\n"
        "    def build(cls, value):\n"
        "        return cls(value)\n"
    )

    result = analyze_python_source("models.py", source)

    child = result.classes[0]
    assert child.qualified_name == "Child"
    assert child.bases == ["Base", "package.Mixin"]
    assert child.docstring == "A child class."
    method = find_function(result, "Child.build")
    assert method.kind == "method"
    assert method.decorators == ["classmethod"]
    assert result.statistics.class_count == 1
    assert result.statistics.method_count == 1


def test_extracts_decorators_and_all_parameter_kinds_and_defaults() -> None:
    source = (
        "@cache(ttl=3)\n"
        "def configure(pos_only, /, required: int, optional: str = 'x', "
        "*items: float, flag: bool, mode='fast', **options: object) -> dict:\n"
        "    return {}\n"
    )

    result = analyze_python_source("configuration.py", source)
    function = result.functions[0]

    assert function.decorators == ["cache(ttl=3)"]
    assert function.return_annotation == "dict"
    assert [
        (parameter.name, parameter.kind, parameter.annotation, parameter.default)
        for parameter in function.parameters
    ] == [
        ("pos_only", "positional_only", None, None),
        ("required", "positional_or_keyword", "int", None),
        ("optional", "positional_or_keyword", "str", "'x'"),
        ("items", "var_positional", "float", None),
        ("flag", "keyword_only", "bool", None),
        ("mode", "keyword_only", None, "'fast'"),
        ("options", "var_keyword", "object", None),
    ]


def test_preserves_absolute_relative_and_aliased_imports() -> None:
    source = (
        "import os\n"
        "import numpy as np\n"
        "from package.module import Thing as Alias, helper\n"
        "from . import sibling\n"
        "from ..parent import item as parent_item\n"
    )

    result = analyze_python_source("package/current.py", source)

    assert [
        (item.kind, item.module, item.imported_name, item.alias, item.relative_level)
        for item in result.imports
    ] == [
        ("import", "os", None, None, 0),
        ("import", "numpy", None, "np", 0),
        ("from_import", "package.module", "Thing", "Alias", 0),
        ("from_import", "package.module", "helper", None, 0),
        ("from_import", None, "sibling", None, 1),
        ("from_import", "parent", "item", "parent_item", 2),
    ]
    assert result.statistics.import_count == 5
    assert result.statistics.import_alias_count == 6


def test_extracts_module_variables_without_evaluating_values() -> None:
    source = (
        "TITLE: str = 'CodeLens'\n"
        "first, second = build_values()\n"
        "def local_scope():\n"
        "    inside = 1\n"
    )

    result = analyze_python_source("settings.py", source)

    assert [
        (variable.name, variable.annotation, variable.value)
        for variable in result.module_variables
    ] == [
        ("TITLE", "str", "'CodeLens'"),
        ("first", None, "build_values()"),
        ("second", None, "build_values()"),
    ]
    assert result.statistics.module_variable_count == 3


def test_function_calls_record_syntactic_expression_and_enclosing_scope() -> None:
    source = (
        "print('module')\n"
        "def work():\n"
        "    service.run()\n"
        "    helper()\n"
    )

    result = analyze_python_source("calls.py", source)

    assert [
        (call.expression, call.enclosing_scope, call.location.start_line)
        for call in result.calls
    ] == [
        ("print", "<module>", 1),
        ("service.run", "work", 3),
        ("helper", "work", 4),
    ]
    assert result.statistics.function_call_count == 3


def test_detects_main_guard_and_reports_its_source_location() -> None:
    source = (
        "def main():\n"
        "    return 0\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )

    result = analyze_python_source("app.py", source)

    assert len(result.entry_points) == 1
    assert result.entry_points[0].enclosing_scope == "<module>"
    assert (
        result.entry_points[0].location.start_line,
        result.entry_points[0].location.end_line,
    ) == (4, 5)


def test_analyzes_existing_repository_file_model() -> None:
    repository_file = RepositoryFile(
        relative_path="src/module.py",
        extension=".py",
        size=len("def run():\n    pass\n"),
        content="def run():\n    pass\n",
    )

    result = analyze_repository_file(repository_file)

    assert result.relative_path == repository_file.relative_path
    assert result.functions[0].qualified_name == "run"


def test_empty_source_is_valid_and_has_zero_counts() -> None:
    result = analyze_python_source("empty.py", "")

    assert result.status == "analyzed"
    assert result.functions == []
    assert result.imports == []
    assert result.statistics.source_line_count == 0
    assert result.statistics.function_count == 0


def test_invalid_python_syntax_returns_warning_instead_of_raising() -> None:
    result = analyze_python_source("broken.py", "def unfinished(:\n    pass\n")

    assert result.status == "invalid"
    assert result.functions == []
    assert "line 1" in result.warnings[0]


@pytest.mark.parametrize(
    ("path", "source", "expected_status"),
    [
        ("README.md", "not Python", "unsupported"),
        ("../outside.py", "pass", "invalid"),
        ("C:/outside.py", "pass", "invalid"),
    ],
)
def test_unsupported_or_unsafe_paths_are_reported(
    path: str,
    source: str,
    expected_status: str,
) -> None:
    result = analyze_python_source(path, source)

    assert result.status == expected_status
    assert result.warnings


@pytest.mark.parametrize(
    ("source", "config"),
    [
        ("x = 1\n" * 4, PythonAnalyzerConfig(max_source_bytes=4)),
        ("x = 1\n" * 4, PythonAnalyzerConfig(max_source_lines=2)),
        ("x = 1\n", PythonAnalyzerConfig(max_ast_nodes=2)),
    ],
)
def test_analysis_resource_limits_return_explicit_status(
    source: str,
    config: PythonAnalyzerConfig,
) -> None:
    result = analyze_python_source("limited.py", source, config=config)

    assert result.status == "limit_exceeded"
    assert result.warnings


def test_analysis_result_is_json_serializable() -> None:
    result = analyze_python_source(
        "jsonable.py",
        "import os\n\ndef run(value: int) -> str:\n    return str(value)\n",
    )

    serialized = result.model_dump_json()
    decoded = json.loads(serialized)

    assert decoded["status"] == "analyzed"
    assert decoded["functions"][0]["qualified_name"] == "run"
    assert decoded["imports"][0]["module"] == "os"
