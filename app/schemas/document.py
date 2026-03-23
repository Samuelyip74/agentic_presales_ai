from datetime import datetime

from pydantic import BaseModel


class DocumentCreate(BaseModel):
    workspace_id: str
    filename: str
    document_type: str
    source: str = "upload"
    storage_uri: str | None = None
    parsed_text: str | None = None
    uploaded_by: str = "system-user"
    metadata_json: str | None = None


class DocumentRead(BaseModel):
    id: str
    workspace_id: str
    filename: str
    document_type: str
    source: str
    storage_uri: str | None = None
    parsed_text: str | None = None
    uploaded_by: str
    uploaded_at: datetime
    metadata_json: str | None = None

    model_config = {"from_attributes": True}


class DocumentTextCreate(BaseModel):
    workspace_id: str
    filename: str
    document_type: str
    parsed_text: str
    source: str = "manual-entry"
    uploaded_by: str = "system-user"


class DocumentDeleteResponse(BaseModel):
    deleted: bool
