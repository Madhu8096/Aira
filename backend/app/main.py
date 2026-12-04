from contextlib import asynccontextmanager
from typing import Annotated
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger, setup_logging
from backend.app.core.security_middleware import SidecarSecurityMiddleware
from backend.app.db.init_db import init_db
from backend.app.db.session import close_db
from backend.app.api.v1.router import api_v1_router

# Load settings and configure logging
settings = get_settings()
setup_logging(settings)
logger = get_logger(__name__)


class HealthResponse(BaseModel):
    """Schema for application health check response."""

    application: str
    status: str
    version: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifespan startup and shutdown lifecycle safely."""
    current_settings = get_settings()
    logger.info(
        "Starting %s v%s in %s mode (debug=%s)",
        current_settings.APP_NAME,
        current_settings.APP_VERSION,
        current_settings.ENVIRONMENT,
        current_settings.DEBUG,
    )
    # Initialize database directory and pragmas safely
    init_db()
    yield
    logger.info("Shutting down %s", current_settings.APP_NAME)
    close_db()


app = FastAPI(
    title=settings.APP_NAME,
    description="Local-first personal AI assistant",
    version=settings.APP_VERSION,
    debug=settings.DEBUG,
    lifespan=lifespan,
)

# Attach SidecarSecurityMiddleware for loopback and token protection
app.add_middleware(SidecarSecurityMiddleware)

# Attach CORSMiddleware to allow local browser preview
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:1420",
        "http://127.0.0.1:1420",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse)
async def health_check(
    current_settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    """Return health and version status of the Aira AI sidecar."""
    return HealthResponse(
        application=current_settings.APP_NAME,
        status="healthy",
        version=current_settings.APP_VERSION,
    )


# Mount versioned API routes
app.include_router(api_v1_router)
