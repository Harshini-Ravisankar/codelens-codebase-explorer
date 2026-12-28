"""Fetch bounded, public repository snapshots from the GitHub REST API."""

import base64
import binascii
import math
import os
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit

import httpx
from pydantic import ValidationError

from app.models.repository import (
    RepositoryCoordinates,
    RepositoryFile,
    RepositoryMetadata,
    RepositorySnapshot,
)

GITHUB_API_BASE_URL = "https://api.github.com"
GITHUB_API_VERSION = "2022-11-28"
_OWNER_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPOSITORY_PATTERN = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?$"
)
_SHA_PATTERN = re.compile(r"^[0-9a-fA-F]{40,64}$")
_API_OWNER = r"[A-Za-z0-9-]{1,39}"
_API_REPOSITORY = r"[A-Za-z0-9._-]{1,100}"
_API_SHA = r"[0-9a-fA-F]{40,64}"
_ENCODED_BRANCH = r"(?:[A-Za-z0-9._~-]|%[0-9A-Fa-f]{2})+"
_IGNORED_DIRECTORIES = {
    ".cache",
    ".gradle",
    ".git",
    ".hg",
    ".next",
    ".mypy_cache",
    ".nox",
    ".pytest_cache",
    ".ruff_cache",
    ".svn",
    ".tox",
    ".turbo",
    ".vite",
    "__pycache__",
    "__pypackages__",
    "bower_components",
    "build",
    "cache",
    "caches",
    "coverage",
    "dist",
    "env",
    "generated",
    "htmlcov",
    "node_modules",
    "out",
    "site-packages",
    "target",
    "venv",
    "virtualenv",
    "virtual_env",
    ".venv",
}
_SENSITIVE_NAMES = {
    ".netrc",
    ".npmrc",
    ".pypirc",
    "authorized_keys",
    "credentials",
    "credentials.py",
    "id_ed25519",
    "id_rsa",
    "secret.py",
    "secrets.py",
    "token.py",
    "tokens.py",
}
_SENSITIVE_SUFFIXES = (
    ".key",
    ".pem",
    ".p12",
    ".pfx",
    ".secret",
    ".token",
)


class RepositoryIngestionError(Exception):
    """Base class for expected repository ingestion failures."""


class InvalidRepositoryURLError(RepositoryIngestionError):
    """The supplied URL is not a safe public GitHub repository URL."""


class RepositoryNotFoundError(RepositoryIngestionError):
    """The repository does not exist or is not publicly accessible."""


class PrivateRepositoryError(RepositoryIngestionError):
    """The repository is private; only public repositories are supported."""


class GitHubRateLimitError(RepositoryIngestionError):
    """GitHub refused the request because an API rate limit was reached."""


class GitHubNetworkError(RepositoryIngestionError):
    """The GitHub API could not be reached within the configured timeout."""


class GitHubAPIError(RepositoryIngestionError):
    """GitHub returned an unexpected response."""


class UnsupportedRepositoryError(RepositoryIngestionError):
    """The repository has no usable default branch or commit."""


class TruncatedRepositoryTreeError(RepositoryIngestionError):
    """GitHub truncated the repository tree, so the snapshot is incomplete."""


class RepositoryLimitError(RepositoryIngestionError):
    """A configured ingestion limit would be exceeded."""


@dataclass(frozen=True)
class RepositoryServiceConfig:
    """Resource limits for one repository ingestion operation."""

    max_file_count: int = 50
    max_file_size_bytes: int = 1_048_576
    max_total_download_bytes: int = 10_485_760
    max_api_requests: int = 53
    request_timeout_seconds: float = 15.0

    def __post_init__(self) -> None:
        integer_limits = (
            self.max_file_count,
            self.max_file_size_bytes,
            self.max_total_download_bytes,
            self.max_api_requests,
        )
        if any(
            isinstance(limit, bool) or not isinstance(limit, int) or limit < 1
            for limit in integer_limits
        ):
            raise ValueError(
                "Repository count and byte limits must be positive integers."
            )
        if (
            isinstance(self.request_timeout_seconds, bool)
            or not isinstance(self.request_timeout_seconds, (int, float))
            or not math.isfinite(self.request_timeout_seconds)
            or self.request_timeout_seconds <= 0
        ):
            raise ValueError("GitHub request timeout must be a positive finite number.")

    @classmethod
    def from_environment(cls) -> "RepositoryServiceConfig":
        """Load optional limit overrides from the process environment."""

        def positive_integer(name: str, default: int) -> int:
            value = os.getenv(name)
            if value is None:
                return default
            try:
                parsed = int(value)
            except ValueError as error:
                raise ValueError(f"{name} must be a positive integer.") from error
            if parsed < 1:
                raise ValueError(f"{name} must be a positive integer.")
            return parsed

        def positive_float(name: str, default: float) -> float:
            value = os.getenv(name)
            if value is None:
                return default
            try:
                parsed = float(value)
            except ValueError as error:
                raise ValueError(f"{name} must be a positive finite number.") from error
            if not math.isfinite(parsed) or parsed <= 0:
                raise ValueError(f"{name} must be a positive finite number.")
            return parsed

        return cls(
            max_file_count=positive_integer("CODELENS_MAX_REPOSITORY_FILES", 50),
            max_file_size_bytes=positive_integer(
                "CODELENS_MAX_FILE_SIZE_BYTES", 1_048_576
            ),
            max_total_download_bytes=positive_integer(
                "CODELENS_MAX_TOTAL_DOWNLOAD_BYTES", 10_485_760
            ),
            max_api_requests=positive_integer("CODELENS_MAX_API_REQUESTS", 53),
            request_timeout_seconds=positive_float(
                "CODELENS_GITHUB_REQUEST_TIMEOUT_SECONDS", 15.0
            ),
        )


@dataclass
class _RequestBudget:
    """Counts API calls across the metadata, tree, and blob requests."""

    limit: int
    used: int = 0

    def consume(self) -> None:
        if self.used >= self.limit:
            raise RepositoryLimitError(
                f"GitHub API request limit ({self.limit}) would be exceeded."
            )
        self.used += 1


class RepositoryService:
    """Retrieve a bounded snapshot of supported files from a public repository."""

    def __init__(
        self,
        *,
        config: RepositoryServiceConfig | None = None,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.config = config or RepositoryServiceConfig.from_environment()
        configured_token = os.getenv("GITHUB_TOKEN") if token is None else token
        self._token = configured_token.strip() if configured_token else None
        if self._token and any(
            character.isspace() or ord(character) < 32 or ord(character) == 127
            for character in self._token
        ):
            raise ValueError("GITHUB_TOKEN must not contain whitespace.")
        self._transport = transport

    def ingest_repository(self, repository_url: str) -> RepositorySnapshot:
        """Fetch public metadata, resolve the default-branch commit, and read files."""

        coordinates = parse_github_repository_url(repository_url)
        owner = quote(coordinates.owner, safe="")
        name = quote(coordinates.name, safe="")
        repository_path = f"/repos/{owner}/{name}"
        budget = _RequestBudget(limit=self.config.max_api_requests)

        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "User-Agent": "CodeLens-Repository-Explorer",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"

        with httpx.Client(
            base_url=GITHUB_API_BASE_URL,
            headers=headers,
            timeout=self.config.request_timeout_seconds,
            follow_redirects=False,
            transport=self._transport,
        ) as client:
            raw_metadata = self._get_json(
                client, repository_path, budget, "repository metadata"
            )
            metadata = self._parse_metadata(raw_metadata, coordinates)

            branch_path = (
                f"{repository_path}/branches/"
                f"{quote(metadata.default_branch, safe='')}"
            )
            branch_data = self._get_json(
                client, branch_path, budget, "default branch"
            )
            commit_sha = self._resolve_commit_sha(branch_data)

            tree_path = f"{repository_path}/git/trees/{commit_sha}?recursive=1"
            tree_data = self._get_json(client, tree_path, budget, "repository tree")
            entries = self._parse_tree(tree_data)
            candidates = self._select_supported_files(entries)
            self._check_file_limits(candidates, budget)
            files = [
                file
                for entry in candidates
                if (file := self._download_file(client, repository_path, entry, budget))
                is not None
            ]

        return RepositorySnapshot(
            repository=metadata,
            commit_sha=commit_sha,
            files=files,
        )

    def _get_json(
        self,
        client: httpx.Client,
        path: str,
        budget: _RequestBudget,
        endpoint_name: str,
    ) -> dict[str, object]:
        self._validate_api_path(path)
        budget.consume()
        try:
            response = client.get(path)
        except httpx.TimeoutException as error:
            raise GitHubNetworkError("The GitHub API request timed out.") from error
        except httpx.RequestError as error:
            raise GitHubNetworkError("Could not connect to the GitHub API.") from error

        if 300 <= response.status_code < 400:
            raise GitHubAPIError("GitHub API redirects are not followed.")
        if response.status_code == 404 and endpoint_name == "repository metadata":
            raise RepositoryNotFoundError(
                "Repository was not found or is not publicly accessible."
            )

        payload: object = {}
        if response.status_code in {403, 429}:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            message = (
                payload.get("message", "")
                if isinstance(payload, dict)
                else ""
            )
            if (
                response.status_code == 429
                or response.headers.get("X-RateLimit-Remaining") == "0"
                or "rate limit" in str(message).lower()
            ):
                raise GitHubRateLimitError("GitHub API rate limit reached.")

        if response.status_code != 200:
            raise GitHubAPIError(
                f"GitHub API returned HTTP {response.status_code} for {endpoint_name}."
            )

        try:
            payload = response.json()
        except ValueError as error:
            raise GitHubAPIError(
                f"GitHub returned invalid JSON for {endpoint_name}."
            ) from error
        if not isinstance(payload, dict):
            raise GitHubAPIError(
                f"GitHub returned an invalid response for {endpoint_name}."
            )
        return payload

    @staticmethod
    def _validate_api_path(path: str) -> None:
        """Allow only the GitHub REST endpoints this service needs."""

        parsed = urlsplit(path)
        patterns = (
            rf"^/repos/{_API_OWNER}/{_API_REPOSITORY}$",
            rf"^/repos/{_API_OWNER}/{_API_REPOSITORY}/branches/{_ENCODED_BRANCH}$",
            rf"^/repos/{_API_OWNER}/{_API_REPOSITORY}/git/trees/{_API_SHA}$",
            rf"^/repos/{_API_OWNER}/{_API_REPOSITORY}/git/blobs/{_API_SHA}$",
        )
        tree_pattern = patterns[2]
        is_approved_path = any(
            re.fullmatch(pattern, parsed.path) for pattern in patterns
        )
        is_tree_endpoint = re.fullmatch(tree_pattern, parsed.path) is not None
        is_approved_query = (
            parsed.query == "recursive=1" if is_tree_endpoint else not parsed.query
        )
        if (
            parsed.scheme
            or parsed.netloc
            or parsed.fragment
            or not is_approved_path
            or not is_approved_query
        ):
            raise GitHubAPIError("Refusing to request an unapproved GitHub API endpoint.")

    @staticmethod
    def _parse_metadata(
        payload: dict[str, object],
        coordinates: RepositoryCoordinates,
    ) -> RepositoryMetadata:
        is_private = payload.get("private")
        if not isinstance(is_private, bool):
            raise GitHubAPIError("GitHub returned invalid repository visibility metadata.")
        if is_private:
            raise PrivateRepositoryError("Only public GitHub repositories are supported.")

        owner_data = payload.get("owner")
        owner = owner_data.get("login") if isinstance(owner_data, dict) else None
        name = payload.get("name")
        default_branch = payload.get("default_branch")
        if not isinstance(owner, str) or not isinstance(name, str):
            raise GitHubAPIError("GitHub returned invalid repository identity metadata.")
        if (
            not isinstance(default_branch, str)
            or not RepositoryService._is_safe_branch_name(default_branch)
        ):
            raise UnsupportedRepositoryError(
                "Repository metadata does not identify a usable default branch."
            )
        if owner.casefold() != coordinates.owner.casefold() or (
            name.casefold() != coordinates.name.casefold()
        ):
            raise GitHubAPIError("GitHub returned metadata for a different repository.")

        try:
            return RepositoryMetadata(
                owner=owner,
                name=name,
                full_name=f"{owner}/{name}",
                default_branch=default_branch,
                is_private=False,
                description=(
                    payload["description"]
                    if isinstance(payload.get("description"), str)
                    else None
                ),
            )
        except ValidationError as error:
            raise GitHubAPIError("GitHub returned invalid repository metadata.") from error

    @staticmethod
    def _resolve_commit_sha(payload: dict[str, object]) -> str:
        commit_data = payload.get("commit")
        sha = commit_data.get("sha") if isinstance(commit_data, dict) else None
        if not isinstance(sha, str) or not _SHA_PATTERN.fullmatch(sha):
            raise UnsupportedRepositoryError(
                "The repository default branch has no valid commit SHA."
            )
        return sha

    @staticmethod
    def _is_safe_branch_name(branch: str) -> bool:
        return (
            bool(branch)
            and len(branch) <= 255
            and "\\" not in branch
            and not any(
                ord(character) < 32 or ord(character) == 127 for character in branch
            )
            and all(part not in {"", ".", ".."} for part in branch.split("/"))
        )

    @staticmethod
    def _parse_tree(payload: dict[str, object]) -> list[dict[str, object]]:
        truncated = payload.get("truncated")
        if truncated is True:
            raise TruncatedRepositoryTreeError(
                "GitHub truncated the repository tree; refusing an incomplete snapshot."
            )
        if truncated is not False:
            raise GitHubAPIError("GitHub returned an invalid repository tree status.")
        entries = payload.get("tree")
        if not isinstance(entries, list) or any(
            not isinstance(entry, dict) for entry in entries
        ):
            raise GitHubAPIError("GitHub returned an invalid repository tree.")
        return entries

    def _select_supported_files(
        self,
        entries: list[dict[str, object]],
    ) -> list[dict[str, object]]:
        candidates: list[dict[str, object]] = []
        seen_paths: set[str] = set()

        for entry in entries:
            path = entry.get("path")
            if not isinstance(path, str) or not self._is_safe_relative_path(path):
                continue
            parts = path.split("/")
            if (
                entry.get("type") != "blob"
                or entry.get("mode") not in {"100644", "100755"}
                or any(part.startswith(".") for part in parts)
                or any(part.lower() in _IGNORED_DIRECTORIES for part in parts[:-1])
                or self._is_sensitive_file(parts[-1])
                or not self._is_supported_file(parts[-1])
            ):
                continue
            if path in seen_paths:
                raise GitHubAPIError("GitHub returned duplicate repository file paths.")
            seen_paths.add(path)

            size = entry.get("size")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise GitHubAPIError(
                    f"GitHub returned an invalid size for supported file {path!r}."
                )
            candidates.append(entry)

        candidates.sort(key=lambda entry: str(entry["path"]).casefold())
        return candidates

    @staticmethod
    def _is_safe_relative_path(path: str) -> bool:
        if (
            not path
            or len(path) > 4096
            or path.startswith("/")
            or "\\" in path
            or any(ord(character) < 32 or ord(character) == 127 for character in path)
        ):
            return False
        parts = path.split("/")
        return all(part not in {"", ".", ".."} for part in parts)

    @staticmethod
    def _is_sensitive_file(file_name: str) -> bool:
        normalized = file_name.casefold()
        return (
            normalized.startswith(".env")
            or normalized in _SENSITIVE_NAMES
            or normalized.endswith(_SENSITIVE_SUFFIXES)
            or normalized.startswith(
                ("credentials.", "secrets.", "id_rsa", "id_ed25519")
            )
        )

    @staticmethod
    def _is_supported_file(file_name: str) -> bool:
        normalized = file_name.casefold()
        if normalized.endswith(".py"):
            return True
        if normalized in {"requirements.txt", "pyproject.toml", "readme"}:
            return True
        return normalized.startswith("readme.")

    def _check_file_limits(
        self,
        candidates: list[dict[str, object]],
        budget: _RequestBudget,
    ) -> None:
        if len(candidates) > self.config.max_file_count:
            raise RepositoryLimitError(
                f"Repository contains more than {self.config.max_file_count} supported files."
            )

        total_size = 0
        for entry in candidates:
            path = str(entry["path"])
            size = int(entry["size"])
            if size > self.config.max_file_size_bytes:
                raise RepositoryLimitError(
                    f"Supported file {path!r} exceeds the "
                    f"{self.config.max_file_size_bytes}-byte file limit."
                )
            total_size += size
        if total_size > self.config.max_total_download_bytes:
            raise RepositoryLimitError(
                "Supported files exceed the configured total download byte limit."
            )
        if budget.used + len(candidates) > budget.limit:
            raise RepositoryLimitError(
                f"Downloading supported files would exceed the "
                f"{budget.limit}-request GitHub API limit."
            )

    def _download_file(
        self,
        client: httpx.Client,
        repository_path: str,
        entry: dict[str, object],
        budget: _RequestBudget,
    ) -> RepositoryFile | None:
        path = str(entry["path"])
        sha = entry.get("sha")
        if not isinstance(sha, str) or not _SHA_PATTERN.fullmatch(sha):
            raise GitHubAPIError(f"GitHub returned an invalid blob SHA for {path!r}.")

        blob = self._get_json(
            client,
            f"{repository_path}/git/blobs/{sha}",
            budget,
            f"file {path!r}",
        )
        if blob.get("encoding") != "base64" or not isinstance(
            blob.get("content"), str
        ):
            raise GitHubAPIError(f"GitHub returned unsupported content for {path!r}.")
        if blob.get("sha") != sha:
            raise GitHubAPIError(f"GitHub returned the wrong blob for {path!r}.")

        encoded_content = "".join(str(blob["content"]).split())
        try:
            content_bytes = base64.b64decode(encoded_content, validate=True)
        except (binascii.Error, ValueError) as error:
            raise GitHubAPIError(
                f"GitHub returned invalid base64 content for {path!r}."
            ) from error

        expected_size = int(entry["size"])
        blob_size = blob.get("size")
        if (
            len(content_bytes) != expected_size
            or isinstance(blob_size, bool)
            or not isinstance(blob_size, int)
            or blob_size != expected_size
        ):
            raise GitHubAPIError(f"GitHub returned an inconsistent size for {path!r}.")
        if b"\x00" in content_bytes:
            return None
        try:
            content = content_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return None

        try:
            return RepositoryFile(
                relative_path=path,
                extension=PurePosixPath(path).suffix.casefold(),
                size=expected_size,
                content=content,
            )
        except ValidationError as error:
            raise GitHubAPIError(f"Could not validate file {path!r}.") from error


def parse_github_repository_url(repository_url: str) -> RepositoryCoordinates:
    """Validate a canonical public GitHub URL and extract owner and repository."""

    if not isinstance(repository_url, str) or len(repository_url) > 2048:
        raise InvalidRepositoryURLError("Provide a valid GitHub repository URL.")
    if (
        not repository_url
        or repository_url != repository_url.strip()
        or any(character.isspace() or ord(character) < 32 for character in repository_url)
        or "\\" in repository_url
    ):
        raise InvalidRepositoryURLError("Repository URL contains unsafe characters.")

    try:
        parsed = urlsplit(repository_url)
    except ValueError as error:
        raise InvalidRepositoryURLError("Repository URL is malformed.") from error

    if (
        parsed.scheme.casefold() != "https"
        or parsed.hostname is None
        or parsed.hostname.casefold() != "github.com"
        or parsed.netloc.casefold() != "github.com"
        or parsed.username is not None
        or parsed.password is not None
        or "@" in parsed.netloc
        or parsed.query
        or parsed.fragment
        or "?" in repository_url
        or "#" in repository_url
    ):
        raise InvalidRepositoryURLError(
            "Only public HTTPS repository URLs from github.com are supported."
        )

    path = parsed.path.rstrip("/")
    segments = path.split("/")[1:] if path.startswith("/") else []
    if len(segments) != 2:
        raise InvalidRepositoryURLError(
            "Repository URL must contain exactly an owner and repository name."
        )
    owner, repository_name = segments
    if repository_name.casefold().endswith(".git"):
        repository_name = repository_name[:-4]
    if (
        not _OWNER_PATTERN.fullmatch(owner)
        or not _REPOSITORY_PATTERN.fullmatch(repository_name)
        or owner in {".", ".."}
        or repository_name in {".", ".."}
    ):
        raise InvalidRepositoryURLError(
            "Repository URL contains an invalid owner or repository name."
        )

    return RepositoryCoordinates(owner=owner, name=repository_name)
