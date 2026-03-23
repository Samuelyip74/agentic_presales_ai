from datetime import datetime

from pydantic import BaseModel


class WorkspaceCreate(BaseModel):
    opportunity_id: str
    name: str
    customer_name: str
    industry: str | None = None
    region: str | None = None
    due_date: str | None = None
    owner_id: str = "system-user"


class WorkspaceUpdate(BaseModel):
    name: str | None = None
    customer_name: str | None = None
    industry: str | None = None
    region: str | None = None
    due_date: str | None = None
    status: str | None = None


class WorkspaceRead(BaseModel):
    id: str
    opportunity_id: str
    name: str
    customer_name: str
    industry: str | None = None
    region: str | None = None
    due_date: str | None = None
    status: str
    owner_id: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
