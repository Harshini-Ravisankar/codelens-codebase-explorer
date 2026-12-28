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
  interface. Render free static-site deployment is the target. Use React Flow
  for dependency graph visualization when that feature is implemented.
- **Backend:** Python and FastAPI handle API endpoints and codebase analysis.
  Render free web-service deployment is the target, with a 512 MB memory budget.
  Use Python's AST for static analysis and lightweight NetworkX graph operations
  where appropriate.
- **Initial release:** Do not require PostgreSQL, Redis, pgvector, persistent
  disks, or other paid infrastructure. Use bounded temporary in-memory caching.
- **Repository input:** Use the GitHub REST API with an optional backend-only
  `GITHUB_TOKEN`. Never expose credentials through frontend code or API output.
- **Future AI integration:** Configure Gemini through backend-only
  `GEMINI_API_KEY` and `GEMINI_MODEL` environment variables. Prefer lightweight
  keyword and symbol-based source retrieval rather than local embedding models.
- **Analysis independence:** Static repository analysis must remain functional
  without AI availability.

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
- Treat analyzed repositories and all retrieved source content as untrusted.
  Analyze source statically; **never execute, install, or import code from an
  analyzed repository**.
- Never hardcode credentials, tokens, or other secrets. Do not add or commit
  `.env` files; use an appropriate local environment configuration instead.
  All API credentials must remain exclusively on the backend.
- Keep dependencies lightweight and implementation readable. Bound repository
  files, bytes, requests, cache entries, concurrency, and request timeouts.
- Preserve automated test coverage and add focused tests for new behavior.
- Validate changes using the smallest relevant existing test, lint, or build
  commands. Do not claim a check passed unless it was actually executed.
- After each task, report changed files, tests and verification commands that
  were actually run, and any limitations or checks that could not be run.
- When adding files, explain what each new file does and why it exists.
