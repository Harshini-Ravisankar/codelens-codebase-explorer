# CodeLens

CodeLens is a portfolio project for exploring GitHub codebases. The monorepo
keeps a React frontend separate from a Python API. It includes a backend health
endpoint, a small frontend status display, and a bounded Python service for
ingesting public GitHub repository files.

AST analysis and file-level dependency graphs are available as standalone
backend services. User authentication, database integration, graph
visualization, and AI features are not implemented yet. Repository ingestion
and analysis read source files as text; they never execute, install, or import
code from an analyzed repository.

## Architecture

- **Frontend (`frontend/`):** React, TypeScript, Vite, Tailwind CSS, and ESLint.
  It requests backend status from `GET /api/health`.
- **Backend (`backend/`):** FastAPI provides the API, Pytest runs tests, and
  CORS is configured for local frontend development. A Python service fetches
  public GitHub metadata and supported files through the official REST API.
  A separate Python AST analyzer extracts source structure, and a NetworkX
  service resolves imports and computes file-level graph metrics without
  executing analyzed code.
- **Future direction:** Graph visualization and software metrics can build on
  the graph results. PostgreSQL, Tree-sitter, and AI retrieval are not part of
  this setup.

## Windows setup (PowerShell)

Prerequisites: Node.js and Python 3.13 installed. From the repository root:

```powershell
Copy-Item .env.example backend\.env
Copy-Item .env.example frontend\.env
py -3.13 -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
npm.cmd --prefix frontend install
```

If PowerShell prevents virtual environment activation, run the environment's
Python directly instead:

```powershell
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

The `.env` files contain local development settings only. Do not commit them.
`.env.example` is the safe template.

## Run the application

Open two PowerShell terminals at the repository root.

**Terminal 1 — backend:**

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --env-file .env
```

The API is available at `http://localhost:8000`; its health endpoint is
`http://localhost:8000/api/health`.

**Terminal 2 — frontend:**

```powershell
npm.cmd --prefix frontend run dev
```

Open the local URL printed by Vite (by default, `http://localhost:5173`). On
this Windows setup, use `npm.cmd` if PowerShell blocks the `npm` script.

## Repository ingestion

The current ingestion service is a backend Python service, not an HTTP endpoint
or frontend feature. It accepts canonical public `https://github.com/owner/repo`
URLs and `.git`/trailing-slash variants. It resolves the default branch to a
commit SHA, then reads Python files, README files, `requirements.txt`, and
`pyproject.toml` through approved `api.github.com` endpoints.

The service filters generated directories, symlinks, submodules, binary files,
and common secret/config files. It enforces file, byte, API-request, and timeout
limits. Configure optional limits and `GITHUB_TOKEN` in the ignored
`backend/.env`; see [`.env.example`](.env.example). It does not execute files
from analyzed repositories.

Run the manual Windows check from the repository root after setting up the
backend environment:

```powershell
.\backend\.venv\Scripts\python.exe backend\scripts\verify_repository_ingestion.py https://github.com/octocat/Hello-World
```

The script prints the pinned commit, selected file paths, sizes, and short
escaped content previews. See [`docs/development-setup.md`](docs/development-setup.md)
for the full setup and configuration details.

## Python source analysis

The standalone analyzer uses Python's built-in `ast` module to report
functions, methods, classes, parameters, imports, module variables, syntactic
calls, and source locations. Call expressions are not resolved to runtime
relationships. Results are typed and JSON-serializable. The analyzer applies
source byte, line-count, and syntax-tree node limits and does not execute
analyzed code.

Run the included local fixture report from the repository root:

```powershell
.\backend\.venv\Scripts\python.exe backend\scripts\verify_python_analysis.py
```

Analyze a local Python file:

```powershell
.\backend\.venv\Scripts\python.exe backend\scripts\verify_python_analysis.py path\to\file.py
```

Optionally ingest and analyze Python files from a public GitHub repository:

```powershell
.\backend\.venv\Scripts\python.exe backend\scripts\verify_python_analysis.py --repository-url https://github.com/owner/repository
```

## Dependency graph

The standalone dependency service consumes Python AST results and creates
directed file imports, preserving import occurrences and source lines. It also
reports cycles, components, dependency counts, topological order when
available, and PageRank as a heuristic. See
[`docs/dependency-resolution.md`](docs/dependency-resolution.md) for import
resolution rules, limitations, and algorithm complexity.

Run the deterministic sample repository report:

```powershell
.\backend\.venv\Scripts\python.exe backend\scripts\verify_dependency_graph.py
```

The dependency graph uses NetworkX for graph construction, components,
topological sorting, and other structural operations. PageRank is implemented
with a small iterative standard-library algorithm rather than NetworkX's
SciPy-backed numerical implementation. This avoids a NumPy/SciPy requirement
and keeps the backend lighter for the project's small repository limits and free
hosting target. Measured memory or hosting performance claims are not made.

## Verification

Run these commands from the repository root:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m pytest
Set-Location ..
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
```

## Unified analysis API

`POST /api/analyze` accepts a public GitHub repository URL:

```json
{
  "repository_url": "https://github.com/owner/repository"
}
```

## Frontend dashboard

The React frontend provides a repository submission workspace and three working
views:

- **Overview:** repository metadata, coverage, summary statistics, entry points,
  and analysis warnings.
- **File Explorer:** searchable hierarchical repository paths and typed AST
  details for the files returned by the backend.
- **Dependency Insights:** sortable file metrics, circular groups, PageRank
  rankings, import findings, components, and dependency ordering.

The dashboard connects to `GET /api/health`, `GET /api/capabilities`, and
`POST /api/analyze`. Set `VITE_API_BASE_URL` for a different local or deployed
backend origin. The UI does not receive or render raw source content.

Interactive dependency graphs, AI assistance, advanced code metrics, and
developer onboarding remain planned sections and are not implemented.

Frontend tests use Vitest and React Testing Library with mocked API responses:

```powershell
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
```

The response identifies the repository and pinned commit, reports repository
and Python file coverage, lists file-level AST results, and includes dependency
graph nodes, edges, cycles, external imports, unresolved imports, PageRank
rankings, and analysis warnings. Raw source content is not returned.

The pipeline uses the existing repository ingestion, Python AST, and dependency
graph services. It first retrieves the immutable commit snapshot, analyzes only
supported Python files, and constructs the graph from those typed results.
Individual syntax errors remain in the file-level results while successful files
continue to analyze.

`GET /api/health` reports API availability. `GET /api/capabilities` reports
supported languages and non-sensitive limits and features. Swagger
documentation is available at `/docs`.

All API errors use a stable JSON envelope:

```json
{
  "error": {
    "code": "INVALID_REPOSITORY_URL",
    "message": "Provide a valid public HTTPS GitHub repository URL."
  }
}
```

## Resource controls and deployment

The backend supports conservative environment-configurable limits:

- `CODELENS_MAX_CONCURRENT_ANALYSES`, default `1`
- `CODELENS_ANALYSIS_TIMEOUT_SECONDS`, default `30`
- `CODELENS_MAX_REQUEST_BODY_BYTES`, default `16384`
- `CODELENS_RATE_LIMIT_REQUESTS`, default `10`
- `CODELENS_RATE_LIMIT_WINDOW_SECONDS`, default `60`
- `CODELENS_CACHE_TTL_SECONDS`, default `300`
- `CODELENS_CACHE_MAX_ENTRIES`, default `32`
- `CODELENS_CACHE_MAX_BYTES`, default `8388608`

The existing `CODELENS_*` repository and GitHub timeout variables remain in
effect. Successful analyses are cached by normalized repository identity and
pinned commit SHA. Failed analyses are never cached. Cache entries expire and
are evicted by entry count or estimated serialized byte size.

The cache and rate limiter are process-local. They reset when a Render service
restarts or scales to another process and are intended for a single-worker
portfolio deployment. Forwarded IP headers are not trusted; the direct client
address is used. Synchronous repository and static-analysis work is run in a
thread executor, while the FastAPI event loop remains responsive. Cancelling
an async deadline wait does not terminate already-running synchronous work;
the concurrency slot remains occupied until that work finishes.

The initial deployment remains a free Render static frontend and free Render
web backend design. No PostgreSQL, Redis, pgvector, persistent disk, Docker,
NumPy, SciPy, or paid service is required. Do not report cache or rate-limit
state as durable or deployment-wide. Remaining memory and cold-start behavior
should be measured before production tuning.

## Project guidance

See [`.github/copilot-instructions.md`](.github/copilot-instructions.md) for
project goals, coding conventions, and safety rules. See
[`docs/development-setup.md`](docs/development-setup.md) for virtual
environment and local configuration details.
