"""Mocked tests for safe, bounded GitHub repository ingestion."""

import base64
import hashlib

import httpx
import pytest

from app.services.repository_service import (
    GitHubAPIError,
    GitHubNetworkError,
    GitHubRateLimitError,
    InvalidRepositoryURLError,
    PrivateRepositoryError,
    RepositoryLimitError,
    RepositoryNotFoundError,
    RepositoryService,
    RepositoryServiceConfig,
    TruncatedRepositoryTreeError,
    UnsupportedRepositoryError,
    parse_github_repository_url,
)

OWNER = "octocat"
REPOSITORY = "Hello-World"
COMMIT_SHA = "a" * 40
REPOSITORY_PATH = f"/repos/{OWNER}/{REPOSITORY}"


@pytest.fixture(autouse=True)
def clear_ingestion_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "GITHUB_TOKEN",
        "CODELENS_MAX_REPOSITORY_FILES",
        "CODELENS_MAX_FILE_SIZE_BYTES",
        "CODELENS_MAX_TOTAL_DOWNLOAD_BYTES",
        "CODELENS_MAX_API_REQUESTS",
        "CODELENS_GITHUB_REQUEST_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)


def source_entry(
    path: str,
    content: bytes,
    *,
    mode: str = "100644",
    kind: str = "blob",
) -> tuple[dict[str, object], str, bytes]:
    sha = hashlib.sha1(path.encode("utf-8")).hexdigest()
    return (
        {
            "path": path,
            "mode": mode,
            "type": kind,
            "sha": sha,
            "size": len(content),
        },
        sha,
        content,
    )


def api_response(
    payload: object,
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    return httpx.Response(status_code, json=payload, headers=headers)


def make_service(
    entries: list[dict[str, object]] | None = None,
    blobs: dict[str, bytes] | None = None,
    *,
    config: RepositoryServiceConfig | None = None,
    token: str | None = None,
    metadata: dict[str, object] | None = None,
    branch: dict[str, object] | None = None,
    tree: dict[str, object] | None = None,
    responses: dict[tuple[str, bytes], httpx.Response | Exception] | None = None,
) -> tuple[RepositoryService, list[httpx.Request]]:
    file_entries = entries or []
    blob_contents = blobs or {}
    default_metadata: dict[str, object] = {
        "owner": {"login": OWNER},
        "name": REPOSITORY,
        "private": False,
        "default_branch": "main",
    }
    default_branch: dict[str, object] = {
        "commit": {"sha": COMMIT_SHA},
    }
    default_tree: dict[str, object] = {
        "truncated": False,
        "tree": file_entries,
    }
    mocked_responses: dict[tuple[str, bytes], httpx.Response | Exception] = {
        (REPOSITORY_PATH, b""): api_response(metadata or default_metadata),
        (f"{REPOSITORY_PATH}/branches/main", b""): api_response(
            branch or default_branch
        ),
        (
            f"{REPOSITORY_PATH}/git/trees/{COMMIT_SHA}",
            b"recursive=1",
        ): api_response(tree or default_tree),
    }
    for sha, content in blob_contents.items():
        mocked_responses[
            (f"{REPOSITORY_PATH}/git/blobs/{sha}", b"")
        ] = api_response(
            {
                "sha": sha,
                "size": len(content),
                "encoding": "base64",
                "content": base64.b64encode(content).decode("ascii"),
            }
        )
    if responses:
        mocked_responses.update(responses)

    calls: list[httpx.Request] = []

    def handle_request(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.url.scheme == "https"
        assert request.url.host == "api.github.com"
        if token is None:
            assert "Authorization" not in request.headers
        else:
            assert request.headers["Authorization"] == f"Bearer {token}"

        result = mocked_responses.get((request.url.path, request.url.query))
        if isinstance(result, Exception):
            raise result
        if result is None:
            return api_response({"message": "unexpected endpoint"}, status_code=500)
        return result

    service = RepositoryService(
        config=config,
        token=token,
        transport=httpx.MockTransport(handle_request),
    )
    return service, calls


@pytest.mark.parametrize(
    ("url", "expected_name"),
    [
        ("https://github.com/octocat/Hello-World", "Hello-World"),
        ("https://github.com/octocat/Hello-World/", "Hello-World"),
        ("https://github.com/octocat/Hello-World.git", "Hello-World"),
        ("https://GITHUB.COM/octocat/Hello-World.git///", "Hello-World"),
    ],
)
def test_parse_public_repository_urls(url: str, expected_name: str) -> None:
    coordinates = parse_github_repository_url(url)

    assert coordinates.owner == OWNER
    assert coordinates.name == expected_name


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/octocat/Hello-World",
        "https://github.com.evil.example/octocat/Hello-World",
        "https://www.github.com/octocat/Hello-World",
        "https://user:password@github.com/octocat/Hello-World",
        "https://github.com@evil.example/octocat/Hello-World",
        "https://github.com:443/octocat/Hello-World",
        "https://github.com/octocat/Hello-World?tab=readme",
        "https://github.com/octocat/Hello-World?",
        "https://github.com/octocat/Hello-World#readme",
        "https://github.com/octocat/Hello-World#",
        "https://github.com/octocat/../Hello-World",
        "https://github.com/octocat/Hello-World/tree/main",
        " https://github.com/octocat/Hello-World",
        "https://github.com/octocat\\Hello-World",
    ],
)
def test_reject_invalid_or_unsafe_repository_urls(url: str) -> None:
    with pytest.raises(InvalidRepositoryURLError):
        parse_github_repository_url(url)


def test_invalid_url_is_rejected_before_any_api_request() -> None:
    service, calls = make_service()

    with pytest.raises(InvalidRepositoryURLError):
        service.ingest_repository("https://example.com/octocat/Hello-World")

    assert calls == []


def test_ingestion_resolves_commit_and_returns_only_safe_supported_text_files() -> None:
    supported_sources = [
        source_entry("src/main.py", b"print('hello')\n"),
        source_entry("README.md", b"# Hello\n"),
        source_entry("requirements.txt", b"fastapi\n"),
        source_entry("pyproject.toml", b"[project]\nname = 'demo'\n"),
        source_entry("binary.py", b"\x00\x01"),
    ]
    ignored_sources = [
        source_entry("node_modules/example.py", b"ignore"),
        source_entry(".cache/example.py", b"ignore"),
        source_entry("venv/lib/example.py", b"ignore"),
        source_entry("__pycache__/example.py", b"ignore"),
        source_entry("target/generated.py", b"ignore"),
        source_entry(".env", b"ignore"),
        source_entry("secrets.py", b"ignore"),
        source_entry("keys/private.pem", b"ignore"),
        source_entry("assets/example.js", b"ignore"),
        source_entry("src/link.py", b"ignore", mode="120000"),
        source_entry("vendor/module.py", b"ignore", mode="160000", kind="commit"),
    ]
    entries = [item[0] for item in supported_sources + ignored_sources]
    blobs = {sha: content for _, sha, content in supported_sources + ignored_sources}
    service, calls = make_service(entries, blobs)

    snapshot = service.ingest_repository(
        "https://github.com/octocat/Hello-World.git/"
    )

    assert snapshot.repository.full_name == "octocat/Hello-World"
    assert snapshot.repository.default_branch == "main"
    assert snapshot.commit_sha == COMMIT_SHA
    assert [
        file.relative_path for file in snapshot.files
    ] == [
        "pyproject.toml",
        "README.md",
        "requirements.txt",
        "src/main.py",
    ]
    main_file = next(file for file in snapshot.files if file.relative_path == "src/main.py")
    assert main_file.extension == ".py"
    assert main_file.size == len(b"print('hello')\n")
    assert main_file.content == "print('hello')\n"
    assert len(calls) == 3 + len(supported_sources)
    assert calls[1].url.path == f"{REPOSITORY_PATH}/branches/main"
    assert calls[2].url.path == f"{REPOSITORY_PATH}/git/trees/{COMMIT_SHA}"
    assert calls[2].url.query == b"recursive=1"


def test_private_repositories_are_rejected() -> None:
    metadata = {
        "owner": {"login": OWNER},
        "name": REPOSITORY,
        "private": True,
        "default_branch": "main",
    }
    service, _ = make_service(metadata=metadata)

    with pytest.raises(PrivateRepositoryError):
        service.ingest_repository(f"https://github.com/{OWNER}/{REPOSITORY}")


def test_missing_repository_is_reported_without_exposing_api_details() -> None:
    service, _ = make_service(
        responses={
            (REPOSITORY_PATH, b""): api_response(
                {"message": "Not Found"}, status_code=404
            )
        }
    )

    with pytest.raises(RepositoryNotFoundError, match="not found"):
        service.ingest_repository(f"https://github.com/{OWNER}/{REPOSITORY}")


def test_repository_without_default_branch_is_unsupported() -> None:
    metadata = {
        "owner": {"login": OWNER},
        "name": REPOSITORY,
        "private": False,
        "default_branch": "",
    }
    service, calls = make_service(metadata=metadata)

    with pytest.raises(UnsupportedRepositoryError, match="default branch"):
        service.ingest_repository(f"https://github.com/{OWNER}/{REPOSITORY}")

    assert len(calls) == 1


def test_truncated_repository_tree_is_rejected_explicitly() -> None:
    service, _ = make_service(tree={"truncated": True, "tree": []})

    with pytest.raises(TruncatedRepositoryTreeError, match="truncated"):
        service.ingest_repository(f"https://github.com/{OWNER}/{REPOSITORY}")


@pytest.mark.parametrize(
    ("config", "contents"),
    [
        (
            RepositoryServiceConfig(max_file_count=1),
            [("README.md", b"a"), ("module.py", b"b")],
        ),
        (
            RepositoryServiceConfig(max_file_size_bytes=2),
            [("module.py", b"abc")],
        ),
        (
            RepositoryServiceConfig(max_total_download_bytes=3),
            [("README.md", b"ab"), ("module.py", b"cd")],
        ),
        (
            RepositoryServiceConfig(max_api_requests=3),
            [("module.py", b"content")],
        ),
    ],
)
def test_resource_limits_fail_before_returning_a_partial_snapshot(
    config: RepositoryServiceConfig,
    contents: list[tuple[str, bytes]],
) -> None:
    sources = [source_entry(path, content) for path, content in contents]
    service, calls = make_service(
        [entry for entry, _, _ in sources],
        {sha: content for _, sha, content in sources},
        config=config,
    )

    with pytest.raises(RepositoryLimitError):
        service.ingest_repository(f"https://github.com/{OWNER}/{REPOSITORY}")

    assert not any("/git/blobs/" in request.url.path for request in calls)


def test_github_rate_limit_is_reported() -> None:
    service, _ = make_service(
        responses={
            (REPOSITORY_PATH, b""): api_response(
                {"message": "API rate limit exceeded"},
                status_code=403,
                headers={"X-RateLimit-Remaining": "0"},
            )
        }
    )

    with pytest.raises(GitHubRateLimitError):
        service.ingest_repository(f"https://github.com/{OWNER}/{REPOSITORY}")


def test_network_failure_is_reported() -> None:
    def fail_request(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    service = RepositoryService(transport=httpx.MockTransport(fail_request))

    with pytest.raises(GitHubNetworkError, match="connect"):
        service.ingest_repository(f"https://github.com/{OWNER}/{REPOSITORY}")


def test_token_is_sent_only_to_github_api_and_redirects_are_not_followed() -> None:
    token = "test-token"
    service, calls = make_service(
        token=token,
        responses={
            (REPOSITORY_PATH, b""): httpx.Response(
                302,
                headers={"Location": "https://untrusted.example/collect"},
            )
        },
    )

    with pytest.raises(GitHubAPIError, match="redirect"):
        service.ingest_repository(f"https://github.com/{OWNER}/{REPOSITORY}")

    assert len(calls) == 1
    assert calls[0].url.host == "api.github.com"
    assert calls[0].headers["Authorization"] == f"Bearer {token}"


@pytest.mark.parametrize(
    "path",
    [
        f"{REPOSITORY_PATH}/issues",
        f"{REPOSITORY_PATH}/git/trees/{COMMIT_SHA}",
        f"{REPOSITORY_PATH}/git/blobs/{'b' * 40}?recursive=1",
        "https://untrusted.example/repos/octocat/Hello-World",
    ],
)
def test_unapproved_github_api_endpoints_are_rejected(path: str) -> None:
    with pytest.raises(GitHubAPIError, match="unapproved"):
        RepositoryService._validate_api_path(path)


def test_token_can_be_loaded_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    token = "test-token-from-environment"
    monkeypatch.setenv("GITHUB_TOKEN", token)
    calls: list[httpx.Request] = []

    def handle_request(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.url.host == "api.github.com"
        assert request.headers["Authorization"] == f"Bearer {token}"
        return api_response({"message": "Not Found"}, status_code=404)

    service = RepositoryService(transport=httpx.MockTransport(handle_request))

    with pytest.raises(RepositoryNotFoundError):
        service.ingest_repository(f"https://github.com/{OWNER}/{REPOSITORY}")

    assert len(calls) == 1


def test_environment_limits_are_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODELENS_MAX_REPOSITORY_FILES", "12")
    monkeypatch.setenv("CODELENS_MAX_FILE_SIZE_BYTES", "2048")
    monkeypatch.setenv("CODELENS_MAX_TOTAL_DOWNLOAD_BYTES", "4096")
    monkeypatch.setenv("CODELENS_MAX_API_REQUESTS", "15")
    monkeypatch.setenv("CODELENS_GITHUB_REQUEST_TIMEOUT_SECONDS", "3.5")

    config = RepositoryServiceConfig.from_environment()

    assert config.max_file_count == 12
    assert config.max_file_size_bytes == 2048
    assert config.max_total_download_bytes == 4096
    assert config.max_api_requests == 15
    assert config.request_timeout_seconds == 3.5
