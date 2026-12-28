"""FastAPI application setup."""

import os
from typing import Awaitable, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.api.routes import router as api_router
from app.services.analysis_service import (
    AnalysisResourceConfig,
    BoundedRateLimiter,
    UnifiedAnalysisService,
)
from app.services.repository_service import RepositoryServiceConfig

cors_origins = [
    origin.strip()
    for origin in os.getenv(
        "BACKEND_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip() and origin.strip() != "*"
]

app = FastAPI(title="CodeLens API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Accept", "Content-Type"],
    allow_credentials=False,
)
app.include_router(api_router, prefix="/api")

resource_config = AnalysisResourceConfig.from_environment()
repository_config = RepositoryServiceConfig.from_environment()

app.state.resource_config = resource_config
app.state.repository_config = repository_config
app.state.rate_limiter = BoundedRateLimiter(
    requests=resource_config.rate_limit_requests,
    window_seconds=resource_config.rate_limit_window_seconds,
)
app.state.analysis_service = UnifiedAnalysisService(
    resource_config=resource_config,
)


@app.middleware("http")
async def enforce_request_body_limit(
    request: Request,
    call_next: Callable[[Request], Awaitable[object]],
) -> object:
    if request.method == "POST" and request.url.path == "/api/analyze":
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > resource_config.max_request_body_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "detail": {
                                "code": "REQUEST_BODY_TOO_LARGE",
                                "message": "Request body exceeds the configured limit.",
                            }
                        },
                    )
            except ValueError:
                return JSONResponse(
                    status_code=400,
                    content={
                        "detail": {
                            "code": "INVALID_REQUEST",
                            "message": "Request headers are invalid.",
                        }
                    },
                )
    return await call_next(request)


@app.exception_handler(ValidationError)
async def validation_error_handler(
    request: Request,
    error: ValidationError,
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "detail": {
                "code": "INVALID_REQUEST",
                "message": "The request body is invalid.",
            }
        },
    )


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(
    request: Request,
    error: RequestValidationError,
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "INVALID_REQUEST",
                "message": "The request body is invalid.",
            }
        },
    )


@app.exception_handler(HTTPException)
async def http_error_handler(
    request: Request,
    error: HTTPException,
) -> JSONResponse:
    if isinstance(error.detail, dict):
        code = str(error.detail.get("code", "HTTP_ERROR"))
        message = str(error.detail.get("message", "The request failed."))
    else:
        code = "HTTP_ERROR"
        message = str(error.detail)
    return JSONResponse(
        status_code=error.status_code,
        headers=error.headers,
        content={
            "error": {
                "code": code,
                "message": message,
            }
        },
    )
