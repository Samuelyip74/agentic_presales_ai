from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services.tools.openai_tools import OpenAIToolRegistry
from app.services.tools.real_tools import RealToolRegistry


def build_tool_registry(db: Session | None):
    settings = get_settings()
    if settings.openai_enabled and settings.openai_api_key:
        return OpenAIToolRegistry(db, settings=settings)
    return RealToolRegistry(db)
