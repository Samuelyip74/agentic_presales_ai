from pydantic import BaseModel


class ProviderStatusRead(BaseModel):
    status: str
    provider: str
    openai_enabled: bool
    has_api_key: bool
    model: str | None = None
    reasoning_effort: str | None = None
