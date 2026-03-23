from datetime import datetime

from pydantic import BaseModel


class BomGenerateRequest(BaseModel):
    workspace_id: str
    solution_option_id: str


class BomItemRead(BaseModel):
    id: str
    workspace_id: str
    solution_option_id: str
    sku: str
    description: str
    quantity: int
    uom: str
    category: str
    optional_flag: bool
    note: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
