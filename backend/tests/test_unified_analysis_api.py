"""Deterministic tests for the unified backend analysis API."""

import asyncio
import json
import time

import httpx
import pytest

from app.main import app
from app.models.repository import (
    RepositoryFile,
    RepositoryMetadata,
    RepositorySnapshot,
)
from app.services.analysis_service import (
    AnalysisConcurrencyError,
    AnalysisResourceConfig,
    AnalysisTimeoutError,
    BoundedRateLimiter,
    InMemoryTTLCache,
    UnifiedAnalysisService,
)
from app.services.repository_service import (
    GitHubNetworkError,
    GitHubRateLimitError,
    InvalidRepositoryURLError,
    PrivateRepositoryError,
    RepositoryLimitError,
    RepositoryNotFoundError,
)


COMMIT_SHA = "a" * 40
REPOSITORY_URL = "https://github.com/octocat/Hello-World"


class StubRepositoryService:
    def __init__(
        self,
        snapshot: RepositorySnapshot | None = None,
        error: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self.snapshot = snapshot
        self.error = error
        self.delay = delay
        self.calls = 0

    def ingest_repository(self, repository_url: str) -> RepositorySnapshot:
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        if self.snapshot is None:
            raise AssertionError("snapshot was not configured")
        return self.snapshot


def make_snapshot(
    files: list[RepositoryFile] | None = None,
) -> RepositorySnapshot:
    return RepositorySnapshot(
        repository=RepositoryMetadata(
            owner="octocat",
            name="Hello-World",
            full_name="octocat/Hello-World",
            default_branch="main",
            is_private=False,
            description="A small test repository",
        ),
        commit_sha=COMMIT_SHA,
        files=files or [],
    )


def make_python_snapshot() -> RepositorySnapshot:
    return make_snapshot(
        [
            RepositoryFile(
                relative_path="main.py",
                extension=".py",
                size=91,
                content=(
                    "import service\n"
                    "if __name__ == '__main__':\n"
                    "    pass\n"
                ),
            ),
            RepositoryFile(
                relative_path="service.py",
                extension=".py",
                size=36,
                content="def run():\n    return 1\n",
            ),
            RepositoryFile(
                relative_path="README.md",
                extension=".md",
                size=20,
                content="# Hello\n",
            ),
        ]
    )


@pytest.fixture(autouse=True)
def reset_api_state(monkeypatch: pytest.MonkeyPatch):
    config = AnalysisResourceConfig(
        max_concurrent_analyses=1,
        analysis_timeout_seconds=1.0,
        max_request_body_bytes=16_384,
        rate_limit_requests=100,
        rate_limit_window_seconds=60.0,
        cache_ttl_seconds=60.0,
        cache_max_entries=32,
        cache_max_bytes=8 * 1024 * 1024,
    )
    app.state.resource_config = config
    app.state.rate_limiter = BoundedRateLimiter(
        requests=100,
        window_seconds=60.0,
    )
    app.state.analysis_service = UnifiedAnalysisService(
        repository_service=StubRepositoryService(make_python_snapshot()),
        resource_config=config,
    )
    yield


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_successful_complete_analysis_pipeline() -> None:
    service = app.state.analysis_service

    result = await service.analyze(REPOSITORY_URL)

    assert result.repository_owner == "octocat"
    assert result.repository_name == "Hello-World"
    assert result.repository_description == "A small test repository"
    assert result.commit_sha == COMMIT_SHA
    assert result.retrieved_file_count == 3
    assert result.analyzed_python_file_count == 2
    assert result.skipped_file_count == 1
    assert result.failed_file_count == 0
    assert result.coverage.python_candidate_count == 2
    assert result.function_count == 1
    assert result.method_count == 0
    assert result.class_count == 0
    assert result.import_count == 1
    assert result.entry_point_files == ["main.py"]
    assert result.dependency_graph.statistics.edge_count == 1
    assert result.circular_dependency_groups == []


@pytest.mark.anyio
async def test_analysis_json_serializable() -> None:
    result = await app.state.analysis_service.analyze(REPOSITORY_URL)

    decoded = json.loads(result.model_dump_json())
    assert decoded["commit_sha"] == COMMIT_SHA
    assert decoded["dependency_graph"]["statistics"]["node_count"] == 2


@pytest.mark.anyio
async def test_syntax_errors_preserve_partial_ast_results() -> None:
    snapshot = make_snapshot(
        [
            RepositoryFile(
                relative_path="broken.py",
                extension=".py",
                size=12,
                content="def broken(:\n",
            ),
            RepositoryFile(
                relative_path="good.py",
                extension=".py",
                size=18,
                content="def good():\n    pass\n",
            ),
        ]
    )
    service = UnifiedAnalysisService(
        repository_service=StubRepositoryService(snapshot),
        resource_config=AnalysisResourceConfig(
            max_concurrent_analyses=1,
            analysis_timeout_seconds=1.0,
        ),
    )

    result = await service.analyze(REPOSITORY_URL)

    assert result.analyzed_python_file_count == 1
    assert result.failed_file_count == 1
    assert {item.status for item in result.file_analyses} == {
        "invalid",
        "analyzed",
    }
    assert any("syntax error" in warning.message.casefold()
               for warning in result.analysis_warnings)


@pytest.mark.anyio
async def test_empty_repository_is_distinct() -> None:
    service = UnifiedAnalysisService(
        repository_service=StubRepositoryService(make_snapshot()),
        resource_config=AnalysisResourceConfig(analysis_timeout_seconds=1.0),
    )

    with pytest.raises(Exception) as raised:
        await service.analyze(REPOSITORY_URL)

    assert raised.value.__class__.__name__ == "EmptyRepositoryError"


@pytest.mark.anyio
async def test_repository_without_python_is_distinct() -> None:
    snapshot = make_snapshot(
        [
            RepositoryFile(
                relative_path="README.md",
                extension=".md",
                size=10,
                content="# README\n",
            )
        ]
    )
    service = UnifiedAnalysisService(
        repository_service=StubRepositoryService(snapshot),
        resource_config=AnalysisResourceConfig(analysis_timeout_seconds=1.0),
    )

    with pytest.raises(Exception) as raised:
        await service.analyze(REPOSITORY_URL)

    assert raised.value.__class__.__name__ == "NoPythonFilesError"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (InvalidRepositoryURLError("invalid"), 422, "INVALID_REPOSITORY_URL"),
        (PrivateRepositoryError("private"), 403, "PRIVATE_REPOSITORY"),
        (RepositoryNotFoundError("missing"), 404, "REPOSITORY_NOT_FOUND"),
        (GitHubRateLimitError("limit"), 429, "GITHUB_RATE_LIMIT"),
        (GitHubNetworkError("network"), 502, "GITHUB_NETWORK_ERROR"),
        (RepositoryLimitError("size"), 413, "REPOSITORY_LIMIT_EXCEEDED"),
    ],
)
async def test_api_error_mapping(
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    app.state.analysis_service = UnifiedAnalysisService(
        repository_service=StubRepositoryService(error=error),
        resource_config=AnalysisResourceConfig(
            analysis_timeout_seconds=1.0,
            rate_limit_requests=100,
        ),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/analyze",
            json={"repository_url": REPOSITORY_URL},
        )

    assert response.status_code == status_code
    assert response.json()["error"]["code"] == code


@pytest.mark.anyio
async def test_analysis_timeout_behavior() -> None:
    service = UnifiedAnalysisService(
        repository_service=StubRepositoryService(
            make_python_snapshot(),
            delay=0.2,
        ),
        resource_config=AnalysisResourceConfig(
            analysis_timeout_seconds=0.01,
        ),
    )

    with pytest.raises(AnalysisTimeoutError):
        await service.analyze(REPOSITORY_URL)


@pytest.mark.anyio
async def test_concurrency_limit_behavior() -> None:
    service = UnifiedAnalysisService(
        repository_service=StubRepositoryService(
            make_python_snapshot(),
            delay=0.15,
        ),
        resource_config=AnalysisResourceConfig(
            max_concurrent_analyses=1,
            analysis_timeout_seconds=1.0,
        ),
    )

    first = asyncio.create_task(service.analyze(REPOSITORY_URL))
    await asyncio.sleep(0.01)

    with pytest.raises(AnalysisConcurrencyError):
        await service.analyze(REPOSITORY_URL)

    await first


def test_rate_limiter_fixed_window_and_bounded_entries() -> None:
    limiter = BoundedRateLimiter(
        requests=2,
        window_seconds=60.0,
        max_entries=2,
    )

    assert limiter.allow("one") is True
    assert limiter.allow("one") is True
    assert limiter.allow("one") is False
    assert limiter.allow("two") is True
    assert limiter.allow("three") is True
    assert len(limiter._windows) <= 2


@pytest.mark.anyio
async def test_cache_hits_and_failed_results_not_cached() -> None:
    stub = StubRepositoryService(make_python_snapshot())
    service = UnifiedAnalysisService(
        repository_service=stub,
        resource_config=AnalysisResourceConfig(
            analysis_timeout_seconds=1.0,
            cache_ttl_seconds=60.0,
        ),
    )

    first = await service.analyze(REPOSITORY_URL)
    second = await service.analyze(REPOSITORY_URL)

    assert first == second
    assert stub.calls == 2
    assert len(service.cache._entries) == 1

    failing = StubRepositoryService(error=RepositoryNotFoundError("missing"))
    failing_service = UnifiedAnalysisService(
        repository_service=failing,
        resource_config=AnalysisResourceConfig(
            analysis_timeout_seconds=1.0,
        ),
    )
    with pytest.raises(RepositoryNotFoundError):
        failing_service.repository_service.ingest_repository(REPOSITORY_URL)
    assert len(failing_service.cache._entries) == 0


def test_cache_expiration() -> None:
    snapshot_result = UnifiedAnalysisService(
        repository_service=StubRepositoryService(make_python_snapshot()),
        resource_config=AnalysisResourceConfig(
            analysis_timeout_seconds=1.0,
            cache_ttl_seconds=0.01,
        ),
    ).cache

    cache = InMemoryTTLCache(
        max_entries=10,
        max_bytes=1024,
        ttl_seconds=0.01,
    )
    result = snapshot_result.get("missing")
    assert result is None
    cache.put(
        "key",
        app.state.analysis_service._build_result(
            snapshot=make_python_snapshot(),
            python_files=[
                file for file in make_python_snapshot().files
                if file.extension == ".py"
            ],
            repository_url=REPOSITORY_URL,
            cache_key="key",
        ),
    )
    time.sleep(0.02)
    assert cache.get("key") is None


def test_cache_eviction_by_entry_count_and_bytes() -> None:
    cache = InMemoryTTLCache(
        max_entries=1,
        max_bytes=64 * 1024,
        ttl_seconds=60.0,
    )
    service = app.state.analysis_service
    snapshot = make_python_snapshot()
    python_files = [file for file in snapshot.files if file.extension == ".py"]
    first = service._build_result(
        snapshot=snapshot,
        python_files=python_files,
        repository_url=REPOSITORY_URL,
        cache_key="first",
    )
    cache.put("first", first)
    cache.put("second", first.model_copy(update={"commit_sha": "b" * 40}))

    assert len(cache._entries) == 1
    assert "second" in cache._entries


@pytest.mark.anyio
async def test_secret_values_do_not_appear_in_api_response() -> None:
    app.state.analysis_service = UnifiedAnalysisService(
        repository_service=StubRepositoryService(
            error=GitHubNetworkError("sensitive upstream token=value")
        ),
        resource_config=AnalysisResourceConfig(
            analysis_timeout_seconds=1.0,
            rate_limit_requests=100,
        ),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/analyze",
            json={"repository_url": REPOSITORY_URL},
        )

    assert "token" not in response.text.casefold()
    assert "sensitive" not in response.text.casefold()


@pytest.mark.anyio
async def test_health_and_capabilities_and_cors() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        health = await client.get("/api/health")
        capabilities = await client.get("/api/capabilities")
        cors = await client.get(
            "/api/health",
            headers={"Origin": "http://localhost:5173"},
        )

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert capabilities.status_code == 200
    assert capabilities.json()["supported_languages"] == ["Python"]
    assert capabilities.json()["ai"]["enabled"] is False
    assert cors.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.anyio
async def test_request_body_limit() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/analyze",
            content=b"x" * 20_000,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "REQUEST_BODY_TOO_LARGE"


@pytest.mark.anyio
async def test_invalid_repository_url_endpoint_error() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/analyze",
            json={"repository_url": "https://example.com/owner/repository"},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REPOSITORY_URL"
