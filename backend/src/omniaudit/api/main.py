"""FastAPI application and health endpoint."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from omniaudit import __version__


class HealthResponse(BaseModel):
    """Application health and version."""

    status: Literal["ok"]
    version: str


def create_app() -> FastAPI:
    """Create and configure the API application."""
    application = FastAPI(title="OmniAudit AI", version=__version__)

    @application.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        """Return the application health and version."""
        return HealthResponse(status="ok", version=__version__)

    return application


app = create_app()
