"""API route definitions."""

from fastapi import APIRouter, HTTPException, Request

from app.models.analysis import AnalysisRequest, UnifiedAnalysisResult
from app.models.health import HealthResponse
from app.services.analysis_service import (
    AnalysisConcurrencyError,
    AnalysisTimeoutError,
    EmptyRepositoryError,
    InvalidAnalysisRequestError,
    NoPythonFilesError,
)
from app.services.repository_service import (
    GitHubAPIError,
    GitHubNetworkError,
    GitHubRateLimitError,
    InvalidRepositoryURLError,
    PrivateRepositoryError,
    RepositoryLimitError,
    RepositoryNotFoundError,
    TruncatedRepositoryTreeError,
    UnsupportedRepositoryError,
)

router = APIRouter()


def _error(
    status_code: int,
    code: str,
    message: str,
) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={
            "code": code,
            "message": message,
        },
    )


@router.get("/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """Return the backend's current availability status."""
    return HealthResponse(status="ok")


@router.post("/analyze", response_model=UnifiedAnalysisResult)
async def analyze_repository(
    payload: AnalysisRequest,
    http_request: Request,
) -> UnifiedAnalysisResult:
    """Analyze a public GitHub repository with bounded static-analysis resources."""

    limiter = http_request.app.state.rate_limiter
    client_id = (
        http_request.client.host
        if http_request.client is not None
        else "unknown"
    )
    if not limiter.allow(client_id):
        raise _error(
            429,
            "RATE_LIMITED",
            "Too many analysis requests; retry later.",
        )

    analysis_service = http_request.app.state.analysis_service
    try:
        return await analysis_service.analyze(payload.repository_url)
    except InvalidAnalysisRequestError:
        raise _error(
            422,
            "INVALID_REPOSITORY_URL",
            "Provide a valid public HTTPS GitHub repository URL.",
        )
    except InvalidRepositoryURLError:
        raise _error(
            422,
            "INVALID_REPOSITORY_URL",
            "Provide a valid public HTTPS GitHub repository URL.",
        )
    except PrivateRepositoryError:
        raise _error(
            403,
            "PRIVATE_REPOSITORY",
            "Only public GitHub repositories are supported.",
        )
    except RepositoryNotFoundError:
        raise _error(
            404,
            "REPOSITORY_NOT_FOUND",
            "The repository was not found or is not publicly accessible.",
        )
    except EmptyRepositoryError:
        raise _error(
            422,
            "EMPTY_REPOSITORY",
            "The repository has no supported retrievable files.",
        )
    except NoPythonFilesError:
        raise _error(
            422,
            "NO_PYTHON_FILES",
            "The repository contains no supported Python files.",
        )
    except GitHubRateLimitError:
        raise _error(
            429,
            "GITHUB_RATE_LIMIT",
            "GitHub API rate limits prevent analysis right now.",
        )
    except GitHubNetworkError:
        raise _error(
            502,
            "GITHUB_NETWORK_ERROR",
            "The GitHub API could not be reached.",
        )
    except RepositoryLimitError:
        raise _error(
            413,
            "REPOSITORY_LIMIT_EXCEEDED",
            "The repository exceeds configured ingestion limits.",
        )
    except (UnsupportedRepositoryError, TruncatedRepositoryTreeError):
        raise _error(
            422,
            "UNSUPPORTED_REPOSITORY",
            "The repository does not provide a complete usable snapshot.",
        )
    except GitHubAPIError:
        raise _error(
            502,
            "GITHUB_API_ERROR",
            "GitHub returned an unexpected API response.",
        )
    except AnalysisTimeoutError:
        raise _error(
            504,
            "ANALYSIS_TIMEOUT",
            "Repository analysis exceeded the configured deadline.",
        )
    except AnalysisConcurrencyError:
        raise _error(
            503,
            "ANALYSIS_BUSY",
            "The analysis service is currently busy.",
        )
    except Exception:
        raise _error(
            500,
            "INTERNAL_ANALYSIS_ERROR",
            "The repository analysis could not be completed.",
        )


@router.get("/capabilities")
async def get_capabilities(http_request: Request) -> dict[str, object]:
    """Expose non-sensitive language, limit, and feature information."""

    config = http_request.app.state.resource_config
    return {
        "supported_languages": ["Python"],
        "available_features": [
            "static_ast_analysis",
            "dependency_graph",
            "cycle_detection",
            "pagerank",
        ],
        "repository_limits": {
            "max_repository_files": (
                http_request.app.state.repository_config.max_file_count
            ),
            "max_file_size_bytes": (
                http_request.app.state.repository_config.max_file_size_bytes
            ),
            "max_total_download_bytes": (
                http_request.app.state.repository_config.max_total_download_bytes
            ),
            "max_github_api_requests": (
                http_request.app.state.repository_config.max_api_requests
            ),
            "github_request_timeout_seconds": (
                http_request.app.state.repository_config.request_timeout_seconds
            ),
        },
        "analysis_limits": {
            "max_concurrent_analyses": config.max_concurrent_analyses,
            "analysis_timeout_seconds": config.analysis_timeout_seconds,
            "max_request_body_bytes": config.max_request_body_bytes,
        },
        "cache": {
            "type": "bounded_in_memory_ttl",
            "ttl_seconds": config.cache_ttl_seconds,
            "max_entries": config.cache_max_entries,
            "max_estimated_bytes": config.cache_max_bytes,
        },
        "ai": {
            "enabled": False,
            "status": "not_implemented",
        },
    }
