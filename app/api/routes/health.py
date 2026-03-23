from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.schemas.system import ProviderStatusRead
from app.services.tools import build_tool_registry


router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/provider", response_model=ProviderStatusRead)
def provider_status(db: Session = Depends(get_db)) -> ProviderStatusRead:
    settings = get_settings()
    provider = build_tool_registry(db)
    return ProviderStatusRead(
        status="ok",
        provider=provider.provider_name(),
        openai_enabled=settings.openai_enabled,
        has_api_key=bool(settings.openai_api_key),
        model=settings.openai_model if settings.openai_api_key else None,
        reasoning_effort=settings.openai_reasoning_effort if settings.openai_api_key else None,
    )
