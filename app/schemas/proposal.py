from datetime import datetime

from pydantic import BaseModel


class ProposalDraftRequest(BaseModel):
    workspace_id: str
    section_name: str
    tone: str = "professional"
    inputs: dict[str, str] | None = None


class ProposalArtifactRead(BaseModel):
    id: str
    workspace_id: str
    artifact_type: str
    title: str
    version: int
    content: str
    created_by: str
    created_at: datetime

    model_config = {"from_attributes": True}
