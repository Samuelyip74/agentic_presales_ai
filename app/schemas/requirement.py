from datetime import datetime

from pydantic import BaseModel


class RequirementExtractionRequest(BaseModel):
    workspace_id: str
    document_id: str | None = None
    text: str | None = None


class RequirementRead(BaseModel):
    id: str
    workspace_id: str
    source_document_id: str | None = None
    source_reference: str | None = None
    category: str
    text: str
    mandatory_flag: bool
    priority: str | None = None
    confidence: float
    normalized_text: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
