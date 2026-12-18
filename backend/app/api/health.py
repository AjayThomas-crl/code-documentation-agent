from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app import __version__
from app.config import Settings, get_settings

router = APIRouter(tags=["health"])


class ProvidersStatus(BaseModel):
    deepseek: bool
    gemini: bool


class HealthResponse(BaseModel):
    status: str
    version: str
    providers: ProvidersStatus


@router.get("/health")
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Liveness check that also reports which LLM providers have API keys configured."""
    return HealthResponse(
        status="ok",
        version=__version__,
        providers=ProvidersStatus(
            deepseek=settings.deepseek_api_key is not None,
            gemini=settings.gemini_api_key is not None,
        ),
    )
