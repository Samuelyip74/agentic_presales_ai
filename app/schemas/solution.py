from datetime import datetime

from pydantic import BaseModel, Field


class SolutionGenerateRequest(BaseModel):
    workspace_id: str
    requirement_ids: list[str] | None = None
    constraints: list[str] = Field(default_factory=list)


class SolutionOptionRead(BaseModel):
    id: str
    workspace_id: str
    name: str
    summary: str
    architecture_text: str
    assumptions_json: str
    exclusions_json: str
    strengths_json: str
    weaknesses_json: str
    risks_json: str
    created_at: datetime

    model_config = {"from_attributes": True}
