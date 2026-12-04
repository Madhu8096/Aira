"""API v1 master router aggregating sub-routers."""

from fastapi import APIRouter

from backend.app.api.v1.conversations import router as conversations_router
from backend.app.api.v1.messages import router as messages_router
from backend.app.api.v1.models import router as models_router
from backend.app.api.v1.voice import router as voice_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(conversations_router)
api_v1_router.include_router(messages_router)
api_v1_router.include_router(models_router)
api_v1_router.include_router(voice_router)
