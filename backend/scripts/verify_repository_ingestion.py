"""Manually verify public GitHub repository ingestion from a local terminal."""

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIRECTORY))
load_dotenv(BACKEND_DIRECTORY / ".env")

from app.services.repository_service import (  # noqa: E402
    RepositoryIngestionError,
    RepositoryService,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch and summarize supported files from a public GitHub repository."
    )
    parser.add_argument(
        "repository_url",
        help="Public repository URL, for example https://github.com/octocat/Hello-World",
    )
    args = parser.parse_args()

    try:
        snapshot = RepositoryService().ingest_repository(args.repository_url)
    except RepositoryIngestionError as error:
        print(f"Repository ingestion failed: {error}", file=sys.stderr)
        return 1

    total_bytes = sum(file.size for file in snapshot.files)
    print(f"Repository: {snapshot.repository.full_name}")
    print(f"Default branch: {snapshot.repository.default_branch}")
    print(f"Commit: {snapshot.commit_sha}")
    print(f"Files: {len(snapshot.files)} ({total_bytes} source bytes)")
    for file in snapshot.files:
        extension = file.extension or "(no extension)"
        preview = repr(file.content[:100])
        print(f"- {file.relative_path} [{extension}, {file.size} bytes]: {preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
