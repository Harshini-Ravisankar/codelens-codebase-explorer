"""Unified, bounded repository ingestion and static analysis pipeline."""

import asyncio
import math
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from app.analyzers.python_analyzer import analyze_repository_file
from app.models.analysis import (
    AnalysisCoverage,
    UnifiedAnalysisResult,
)
from app.models.dependency_graph import (
    DependencyAnalysisWarning,
)
from app.models.repository import RepositorySnapshot
from app.services.dependency_service import DependencyService
from app.services.repository_service import (
    RepositoryService,
    RepositoryServiceConfig,
    parse_github_repository_url,
)


class AnalysisError(Exception):
    """Base class for structured analysis API errors."""


class InvalidAnalysisRequestError(AnalysisError):
    pass


class EmptyRepositoryError(AnalysisError):
    pass


class NoPythonFilesError(AnalysisError):
    pass


class AnalysisTimeoutError(AnalysisError):
    pass


class AnalysisConcurrencyError(AnalysisError):
    pass


@dataclass(frozen=True)
class AnalysisResourceConfig:
    """Lightweight resource controls for the unified analysis API."""

    max_concurrent_analyses: int = 1
    analysis_timeout_seconds: float = 30.0
    max_request_body_bytes: int = 16_384
    rate_limit_requests: int = 10
    rate_limit_window_seconds: float = 60.0
    cache_ttl_seconds: float = 300.0
    cache_max_entries: int = 32
    cache_max_bytes: int = 8 * 1024 * 1024

    def __post_init__(self) -> None:
        integers = (
            self.max_concurrent_analyses,
            self.max_request_body_bytes,
            self.rate_limit_requests,
            self.cache_max_entries,
            self.cache_max_bytes,
        )
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 1
               for value in integers):
            raise ValueError("Analysis integer resource limits must be positive.")
        floats = (
            self.analysis_timeout_seconds,
            self.rate_limit_window_seconds,
            self.cache_ttl_seconds,
        )
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or value <= 0
            or not math.isfinite(float(value))
            for value in floats
        ):
            raise ValueError("Analysis time and TTL limits must be positive.")

    @classmethod
    def from_environment(cls) -> "AnalysisResourceConfig":
        def positive_int(name: str, default: int) -> int:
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
                raise ValueError(f"{name} must be a positive number.") from error
            if parsed <= 0 or parsed != parsed or parsed == float("inf"):
                raise ValueError(f"{name} must be a positive finite number.")
            return parsed

        return cls(
            max_concurrent_analyses=positive_int(
                "CODELENS_MAX_CONCURRENT_ANALYSES", 1
            ),
            analysis_timeout_seconds=positive_float(
                "CODELENS_ANALYSIS_TIMEOUT_SECONDS", 30.0
            ),
            max_request_body_bytes=positive_int(
                "CODELENS_MAX_REQUEST_BODY_BYTES", 16_384
            ),
            rate_limit_requests=positive_int(
                "CODELENS_RATE_LIMIT_REQUESTS", 10
            ),
            rate_limit_window_seconds=positive_float(
                "CODELENS_RATE_LIMIT_WINDOW_SECONDS", 60.0
            ),
            cache_ttl_seconds=positive_float(
                "CODELENS_CACHE_TTL_SECONDS", 300.0
            ),
            cache_max_entries=positive_int(
                "CODELENS_CACHE_MAX_ENTRIES", 32
            ),
            cache_max_bytes=positive_int(
                "CODELENS_CACHE_MAX_BYTES", 8 * 1024 * 1024
            ),
        )


class InMemoryTTLCache:
    """Small count- and byte-bounded TTL cache."""

    def __init__(self, *, max_entries: int, max_bytes: int, ttl_seconds: float):
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.ttl_seconds = ttl_seconds
        self._entries: OrderedDict[str, tuple[float, int, UnifiedAnalysisResult]] = (
            OrderedDict()
        )
        self._total_bytes = 0
        self._lock = threading.Lock()

    def get(self, key: str) -> UnifiedAnalysisResult | None:
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            expires_at, size, result = item
            if expires_at <= now:
                del self._entries[key]
                self._total_bytes -= size
                return None
            self._entries.move_to_end(key)
            return result.model_copy(deep=True)

    def put(self, key: str, result: UnifiedAnalysisResult) -> bool:
        serialized = result.model_dump_json().encode("utf-8")
        size = len(serialized)
        if size > self.max_bytes:
            return False
        now = time.monotonic()
        with self._lock:
            existing = self._entries.pop(key, None)
            if existing is not None:
                self._total_bytes -= existing[1]
            self._entries[key] = (now + self.ttl_seconds, size, result.model_copy(deep=True))
            self._total_bytes += size
            self._evict(now)
            return True

    def _evict(self, now: float) -> None:
        for key, (expires_at, size, _) in list(self._entries.items()):
            if expires_at <= now:
                del self._entries[key]
                self._total_bytes -= size
        while (
            len(self._entries) > self.max_entries
            or self._total_bytes > self.max_bytes
        ):
            _, (_, size, _) = self._entries.popitem(last=False)
            self._total_bytes -= size

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._total_bytes = 0


class BoundedRateLimiter:
    """Per-process, per-client fixed-window rate limiter."""

    def __init__(self, *, requests: int, window_seconds: float, max_entries: int = 1024):
        self.requests = requests
        self.window_seconds = window_seconds
        self.max_entries = max_entries
        self._windows: dict[str, tuple[float, int]] = {}
        self._lock = threading.Lock()

    def allow(self, client_id: str) -> bool:
        now = time.monotonic()
        with self._lock:
            for identity, (started_at, _) in list(self._windows.items()):
                if now - started_at >= self.window_seconds:
                    del self._windows[identity]
            window = self._windows.get(client_id)
            if window is None:
                if len(self._windows) >= self.max_entries:
                    oldest = min(
                        self._windows,
                        key=lambda identity: self._windows[identity][0],
                    )
                    del self._windows[oldest]
                self._windows[client_id] = (now, 1)
                return True
            started_at, count = window
            if count >= self.requests:
                return False
            self._windows[client_id] = (started_at, count + 1)
            return True


class UnifiedAnalysisService:
    """Coordinate bounded repository analysis and successful-result caching."""

    def __init__(
        self,
        *,
        repository_service: RepositoryService | None = None,
        resource_config: AnalysisResourceConfig | None = None,
    ) -> None:
        self.resource_config = resource_config or AnalysisResourceConfig.from_environment()
        self.repository_service = repository_service or RepositoryService(
            config=RepositoryServiceConfig.from_environment()
        )
        self.dependency_service = DependencyService()
        self._semaphore = threading.BoundedSemaphore(
            self.resource_config.max_concurrent_analyses
        )
        self.cache = InMemoryTTLCache(
            max_entries=self.resource_config.cache_max_entries,
            max_bytes=self.resource_config.cache_max_bytes,
            ttl_seconds=self.resource_config.cache_ttl_seconds,
        )

    def normalize_repository_identity(self, repository_url: str) -> str:
        coordinates = parse_github_repository_url(repository_url)
        return f"{coordinates.owner.casefold()}/{coordinates.name.casefold()}"

    async def analyze(self, repository_url: str) -> UnifiedAnalysisResult:
        try:
            normalized_identity = self.normalize_repository_identity(repository_url)
        except Exception as error:
            raise InvalidAnalysisRequestError(
                "Provide a valid public HTTPS GitHub repository URL."
            ) from error

        if not self._semaphore.acquire(blocking=False):
            raise AnalysisConcurrencyError(
                "The analysis service is currently busy."
            )
        try:
            future = asyncio.get_running_loop().run_in_executor(
                None,
                lambda: self._analyze_and_cache(normalized_identity, repository_url),
            )
            try:
                result = await asyncio.wait_for(
                    asyncio.shield(future),
                    timeout=self.resource_config.analysis_timeout_seconds,
                )
            except asyncio.TimeoutError as error:
                future.add_done_callback(
                    lambda _completed: self._semaphore.release()
                )
                raise AnalysisTimeoutError(
                    "Repository analysis exceeded the configured deadline."
                ) from error
            except BaseException:
                if future.done():
                    self._semaphore.release()
                else:
                    future.add_done_callback(
                        lambda _completed: self._semaphore.release()
                    )
                raise
            else:
                self._semaphore.release()
                return result
        except BaseException:
            raise

    def _analyze_and_cache(
        self,
        normalized_identity: str,
        repository_url: str,
    ) -> UnifiedAnalysisResult:
        snapshot = self.repository_service.ingest_repository(repository_url)
        if not snapshot.files:
            raise EmptyRepositoryError(
                "The repository contains no supported retrievable files."
            )

        python_files = [
            file for file in snapshot.files
            if file.relative_path.casefold().endswith(".py")
        ]
        if not python_files:
            raise NoPythonFilesError(
                "The repository contains no supported Python files."
            )

        cache_key = (
            f"{normalized_identity}@{snapshot.commit_sha.casefold()}"
        )
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        return self._build_result(
            snapshot=snapshot,
            python_files=python_files,
            repository_url=repository_url,
            cache_key=cache_key,
        )

    def _build_result(
        self,
        *,
        snapshot: RepositorySnapshot,
        python_files,
        repository_url: str,
        cache_key: str,
    ) -> UnifiedAnalysisResult:
        file_analyses = [
            analyze_repository_file(repository_file)
            for repository_file in python_files
        ]
        graph = self.dependency_service.build_graph(file_analyses)

        analyzed_count = sum(
            analysis.status == "analyzed" for analysis in file_analyses
        )
        failed_count = sum(
            analysis.status in {"invalid", "limit_exceeded"}
            for analysis in file_analyses
        )
        skipped_count = len(snapshot.files) - len(python_files)

        function_count = sum(
            sum(
                function.kind == "module_function"
                for function in analysis.functions
            )
            for analysis in file_analyses
        )
        method_count = sum(
            sum(
                function.kind == "method"
                for function in analysis.functions
            )
            for analysis in file_analyses
        )
        class_count = sum(len(analysis.classes) for analysis in file_analyses)
        import_count = sum(
            len(analysis.imports) for analysis in file_analyses
        )
        total_source_lines = sum(
            analysis.statistics.source_line_count
            for analysis in file_analyses
        )
        entry_point_files = sorted(
            {
                analysis.relative_path
                for analysis in file_analyses
                if analysis.entry_points
            }
        )

        warnings: list[DependencyAnalysisWarning] = list(
            graph.analysis_warnings
        )
        for analysis in file_analyses:
            for message in analysis.warnings:
                warnings.append(
                    DependencyAnalysisWarning(
                        path=analysis.relative_path,
                        message=message,
                    )
                )
        warnings = sorted(
            warnings,
            key=lambda warning: (warning.path, warning.message),
        )

        coverage = AnalysisCoverage(
            retrieved_file_count=len(snapshot.files),
            python_candidate_count=len(python_files),
            analyzed_python_file_count=analyzed_count,
            skipped_file_count=skipped_count,
            failed_file_count=failed_count,
        )
        result = UnifiedAnalysisResult(
            repository_owner=snapshot.repository.owner,
            repository_name=snapshot.repository.name,
            repository_description=snapshot.repository.description,
            repository_url=repository_url,
            default_branch=snapshot.repository.default_branch,
            commit_sha=snapshot.commit_sha,
            retrieved_file_count=len(snapshot.files),
            analyzed_python_file_count=analyzed_count,
            skipped_file_count=skipped_count,
            failed_file_count=failed_count,
            total_source_lines=total_source_lines,
            function_count=function_count,
            method_count=method_count,
            class_count=class_count,
            import_count=import_count,
            entry_point_files=entry_point_files,
            file_analyses=file_analyses,
            dependency_graph=graph,
            circular_dependency_groups=graph.circular_dependency_groups,
            pagerank_importance_rankings=graph.file_importance_rankings,
            external_imports=graph.external_imports,
            unresolved_imports=graph.unresolved_imports,
            ambiguous_import_warnings=graph.ambiguous_import_warnings,
            analysis_warnings=warnings,
            coverage=coverage,
        )
        self.cache.put(cache_key, result)
        return result
