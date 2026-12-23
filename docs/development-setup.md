# Local development setup

This guide covers the initial CodeLens frontend and API on Windows with
PowerShell. Install Node.js and Python 3.13 first.

## Environment files

From the repository root, create separate local environment files for Vite and
Uvicorn:

```powershell
Copy-Item .env.example backend\.env
Copy-Item .env.example frontend\.env
```

`BACKEND_CORS_ORIGINS` controls which local browser origins can call the API.
`VITE_API_BASE_URL` tells the frontend where to find the backend. The example
values work with the default development ports. `GITHUB_TOKEN` is optional and
only sent to `api.github.com`; leave it blank to use unauthenticated public API
access. The `CODELENS_*` variables configure repository ingestion limits for
file count, per-file bytes, total source bytes, API requests, and request
timeout. These files are ignored by Git; keep real tokens and local overrides
out of `.env.example`.

## Create the Python virtual environment

Run these commands from the repository root:

```powershell
py -3.13 -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
```

If PowerShell's execution policy prevents activation, skip activation and use
the environment's Python directly:

```powershell
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

Install frontend dependencies from the repository root:

```powershell
npm.cmd --prefix frontend install
```

Use `npm.cmd` in PowerShell if its execution policy blocks `npm.ps1`.

## Start the services

Open two PowerShell terminals in the repository root.

In the first terminal, start the API:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --env-file .env
```

In the second terminal, start the frontend:

```powershell
npm.cmd --prefix frontend run dev
```

Open `http://localhost:5173`. The page requests
`http://localhost:8000/api/health` and displays the connection status.

## Manually verify repository ingestion

From the repository root, run the verification script with a public GitHub
repository URL:

```powershell
.\backend\.venv\Scripts\python.exe backend\scripts\verify_repository_ingestion.py https://github.com/octocat/Hello-World
```

The script reads `backend/.env` if present, fetches files through the GitHub
REST API, and prints the pinned commit and selected file paths with short
escaped content previews. It does not execute repository code. To use a token,
set `GITHUB_TOKEN` in the ignored `backend/.env` or in the current PowerShell
environment; never commit the token.

## Test and build

From the repository root:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m pytest
Set-Location ..
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
```
