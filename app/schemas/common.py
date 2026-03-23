from typing import Any, Literal

from pydantic import BaseModel, Field


class EvidenceRef(BaseModel):
    source_title: str
    source_type: str
    source_reference: str | None = None
    snippet_text: str
    relevance_score: float = 0.0


class ToolResult(BaseModel):
    status: Literal["success", "error", "partial"]
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    confidence: float = 0.0
