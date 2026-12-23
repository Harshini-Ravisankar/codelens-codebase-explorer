"""API route definitions."""

from fastapi import APIRouter

from app.models.health import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """Return the backend's current availability status."""
    return HealthResponse(status="ok")
