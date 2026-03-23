from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Presales Agentic AI Platform"
    app_version: str = "0.1.0"
    api_prefix: str = "/api"
    database_url: str = "sqlite:///./presales_agentic_ai.db"
    document_storage_dir: str = "./data/documents"
    openai_enabled: bool = True
    openai_api_key: str | None = Field(default=None, validation_alias=AliasChoices("OPENAI_API_KEY", "PRESALES_OPENAI_API_KEY"))
    openai_model: str = Field(default="gpt-5", validation_alias=AliasChoices("OPENAI_MODEL", "PRESALES_OPENAI_MODEL"))
    openai_reasoning_effort: str = Field(
        default="low",
        validation_alias=AliasChoices("OPENAI_REASONING_EFFORT", "PRESALES_OPENAI_REASONING_EFFORT"),
    )

    model_config = SettingsConfigDict(env_file=".env", env_prefix="PRESALES_", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
