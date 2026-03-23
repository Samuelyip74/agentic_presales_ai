from datetime import datetime

from pydantic import BaseModel


class ComplianceBuildRequest(BaseModel):
    workspace_id: str
    solution_option_id: str
    requirement_ids: list[str] | None = None


class ComplianceItemRead(BaseModel):
    id: str
    workspace_id: str
    requirement_id: str
    solution_option_id: str
    compliance_status: str
    response_text: str
    assumptions_text: str | None = None
    evidence_json: str
    reviewer_note: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
