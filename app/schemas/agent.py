from datetime import datetime

from pydantic import BaseModel, Field


class AgentRunRequest(BaseModel):
    workspace_id: str
    user_id: str = "system-user"
    instruction: str
    approval_flags: dict[str, bool] = Field(default_factory=dict)


class AgentRunResponse(BaseModel):
    run_id: str
    workspace_id: str
    status: str
    summary: str
    provider: str
    outputs: dict
    warnings: list[str] = Field(default_factory=list)
    pending_approval: str | None = None
    instruction: str | None = None
    current_action: str | None = None


class AgentRunAccepted(BaseModel):
    run_id: str
    workspace_id: str
    status: str


class AgentRunCancelResponse(BaseModel):
    run_id: str
    workspace_id: str
    status: str
    summary: str


class AgentRunStatusRead(BaseModel):
    run_id: str
    workspace_id: str
    status: str
    summary: str
    provider: str
    outputs: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    pending_approval: str | None = None
    instruction: str | None = None
    current_action: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class AgentRunLogRead(BaseModel):
    id: str
    workspace_id: str
    run_id: str
    user_id: str
    step_number: int
    agent_action: str
    tool_name: str | None = None
    tool_input_json: str | None = None
    tool_output_json: str | None = None
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}
