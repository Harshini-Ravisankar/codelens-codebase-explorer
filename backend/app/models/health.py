"""Response model for the backend health endpoint."""

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Indicates that the API process is available."""

    status: Literal["ok"]
