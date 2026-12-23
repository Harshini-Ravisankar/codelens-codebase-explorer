# Copilot Instructions

## Project goals

CodeLens is an educational portfolio project: an intelligent GitHub codebase
explorer that helps developers understand repository structure. The project
will build toward static code analysis, dependency graphs, software metrics,
and eventually AI-powered repository explanations. Keep implementations
production-minded, clear, and approachable for a junior computer science
student.

## Architecture

Keep the frontend and backend responsibilities separate:

- **Frontend:** React, TypeScript, Vite, and Tailwind CSS handle the user
  interface. Use React Flow for dependency graph visualization when that
  feature is implemented.
- **Backend:** Python and FastAPI handle API endpoints and codebase analysis.
  Use Python's AST for static analysis and NetworkX for dependency graph
  operations where appropriate.
- **Future technologies:** PostgreSQL, Tree-sitter, and AI retrieval are
  planned additions, not assumptions about the current implementation.

Keep API contracts explicit. Frontend components should focus on presentation
and user interaction; analysis and repository processing belong in backend
modules.

## Coding conventions

- Use modular, readable code and descriptive names.
- Prefer simple, direct solutions over unnecessary dependencies, layers, or
  abstractions.
- Preserve type safety. Use TypeScript types and Python type hints for public
  functions, API boundaries, and non-obvious data structures.
- Document behavior where it is not clear from names and types. Keep comments
  focused on explaining non-obvious decisions.
- Follow the existing formatting, naming, and testing patterns in the relevant
  part of the project.
- Write focused tests for core functionality and important edge cases.

## Development and safety rules

- Make only changes needed for the current task; do not implement unrelated or
  future features.
- Treat analyzed repositories and their contents as untrusted input. Analyze
  source statically; **never execute code from an analyzed repository**.
- Never hardcode credentials, tokens, or other secrets. Do not add or commit
  `.env` files; use an appropriate local environment configuration instead.
- Validate changes using the smallest relevant existing test, lint, or build
  commands. Do not claim a check passed unless it was actually executed.
- After each task, report changed files, tests and verification commands that
  were actually run, and any limitations or checks that could not be run.
- When adding files, explain what each new file does and why it exists.
