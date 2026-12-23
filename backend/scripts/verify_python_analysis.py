"""Print a readable static analysis report for a local or GitHub Python file."""

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]
FIXTURE_PATH = BACKEND_DIRECTORY / "tests" / "fixtures" / "python_analysis_sample.py"
sys.path.insert(0, str(BACKEND_DIRECTORY))
load_dotenv(BACKEND_DIRECTORY / ".env")

from app.analyzers.python_analyzer import analyze_python_source  # noqa: E402
from app.models.python_analysis import PythonFileAnalysis  # noqa: E402
from app.services.repository_service import (  # noqa: E402
    RepositoryIngestionError,
    RepositoryService,
)


def print_report(analysis: PythonFileAnalysis) -> None:
    """Display the structured result without printing full source files."""

    statistics = analysis.statistics
    print(f"\nFile: {analysis.relative_path}")
    print(f"Status: {analysis.status}")
    print(
        "Statistics: "
        f"{statistics.function_count} functions, "
        f"{statistics.method_count} methods, "
        f"{statistics.class_count} classes, "
        f"{statistics.import_count} import statements "
        f"({statistics.import_alias_count} imported names), "
        f"{statistics.module_variable_count} module variables, "
        f"{statistics.function_call_count} syntactic calls, "
        f"{statistics.async_function_count} async functions, "
        f"{statistics.nested_function_count} nested functions, "
        f"{statistics.source_line_count} source lines"
    )

    if analysis.functions:
        print("Functions:")
        for function in analysis.functions:
            async_marker = "async " if function.is_async else ""
            parameters = ", ".join(
                f"{parameter.name}: {parameter.kind}"
                for parameter in function.parameters
            )
            print(
                f"  - {async_marker}{function.kind} "
                f"{function.qualified_name}({parameters}) "
                f"[lines {function.location.start_line}-{function.location.end_line}]"
            )
            if function.decorators:
                print(f"      decorators: {', '.join(function.decorators)}")
            if function.docstring:
                print(f"      docstring: {function.docstring.splitlines()[0]}")

    if analysis.classes:
        print("Classes:")
        for class_analysis in analysis.classes:
            bases = f"({', '.join(class_analysis.bases)})" if class_analysis.bases else ""
            print(
                f"  - {class_analysis.qualified_name}{bases} "
                f"[lines {class_analysis.location.start_line}-"
                f"{class_analysis.location.end_line}]"
            )

    if analysis.imports:
        print("Imports:")
        for imported in analysis.imports:
            if imported.kind == "import":
                description = f"import {imported.module}"
            else:
                dots = "." * imported.relative_level
                module = imported.module or ""
                description = (
                    f"from {dots}{module} import {imported.imported_name}"
                )
            if imported.alias:
                description += f" as {imported.alias}"
            print(
                f"  - {description} "
                f"[scope {imported.scope}, line {imported.location.start_line}]"
            )

    if analysis.module_variables:
        print("Module variables:")
        for variable in analysis.module_variables:
            print(f"  - {variable.name} [line {variable.location.start_line}]")

    if analysis.calls:
        print("Syntactic calls (not resolved runtime relationships):")
        for call in analysis.calls:
            print(
                f"  - {call.expression} in {call.enclosing_scope} "
                f"[line {call.location.start_line}]"
            )

    if analysis.entry_points:
        print("Entry-point guards:")
        for entry_point in analysis.entry_points:
            print(
                f"  - {entry_point.enclosing_scope} "
                f"[lines {entry_point.location.start_line}-"
                f"{entry_point.location.end_line}]"
            )

    if analysis.warnings:
        print("Warnings:")
        for warning in analysis.warnings:
            print(f"  - {warning}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Statically inspect Python source from a local file or public GitHub repository."
        )
    )
    parser.add_argument(
        "source_file",
        nargs="?",
        type=Path,
        default=FIXTURE_PATH,
        help="Local Python file (defaults to the included sample fixture).",
    )
    parser.add_argument(
        "--repository-url",
        help="Also analyze Python files fetched from this public GitHub repository.",
    )
    args = parser.parse_args()

    if args.repository_url:
        try:
            snapshot = RepositoryService().ingest_repository(args.repository_url)
        except RepositoryIngestionError as error:
            print(f"Repository ingestion failed: {error}", file=sys.stderr)
            return 1
        python_files = [
            file for file in snapshot.files if file.extension.casefold() == ".py"
        ]
        if not python_files:
            print("No supported Python files were found in the repository.")
            return 0
        print(
            f"Repository: {snapshot.repository.full_name} "
            f"(commit {snapshot.commit_sha})"
        )
        for repository_file in python_files:
            print_report(
                analyze_python_source(
                    repository_file.relative_path,
                    repository_file.content,
                )
            )
        return 0

    try:
        source_content = args.source_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        print(f"Could not read Python source file: {error}", file=sys.stderr)
        return 1

    print_report(analyze_python_source(args.source_file.name, source_content))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
