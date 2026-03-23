from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(primary_key=True)
    opportunity_id: Mapped[str] = mapped_column(index=True)
    name: Mapped[str]
    customer_name: Mapped[str]
    industry: Mapped[str | None]
    region: Mapped[str | None]
    due_date: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="draft")
    owner_id: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    filename: Mapped[str]
    document_type: Mapped[str]
    source: Mapped[str]
    storage_uri: Mapped[str | None]
    parsed_text: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[str]
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    metadata_json: Mapped[str | None] = mapped_column(Text)


class Requirement(Base):
    __tablename__ = "requirements"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    source_document_id: Mapped[str | None]
    source_reference: Mapped[str | None]
    category: Mapped[str]
    text: Mapped[str] = mapped_column(Text)
    mandatory_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[str | None]
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    normalized_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EvidenceSnippet(Base):
    __tablename__ = "evidence_snippets"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    source_document_id: Mapped[str | None]
    source_title: Mapped[str]
    source_type: Mapped[str]
    snippet_text: Mapped[str] = mapped_column(Text)
    source_reference: Mapped[str | None]
    relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SolutionOption(Base):
    __tablename__ = "solution_options"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    name: Mapped[str]
    summary: Mapped[str] = mapped_column(Text)
    architecture_text: Mapped[str] = mapped_column(Text)
    assumptions_json: Mapped[str]
    exclusions_json: Mapped[str]
    strengths_json: Mapped[str]
    weaknesses_json: Mapped[str]
    risks_json: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ComplianceItem(Base):
    __tablename__ = "compliance_items"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    requirement_id: Mapped[str] = mapped_column(ForeignKey("requirements.id"))
    solution_option_id: Mapped[str] = mapped_column(ForeignKey("solution_options.id"))
    compliance_status: Mapped[str]
    response_text: Mapped[str] = mapped_column(Text)
    assumptions_text: Mapped[str | None] = mapped_column(Text)
    evidence_json: Mapped[str]
    reviewer_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BomItem(Base):
    __tablename__ = "bom_items"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    solution_option_id: Mapped[str] = mapped_column(ForeignKey("solution_options.id"))
    sku: Mapped[str]
    description: Mapped[str]
    quantity: Mapped[int] = mapped_column(Integer)
    uom: Mapped[str]
    category: Mapped[str]
    optional_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ProposalArtifact(Base):
    __tablename__ = "proposal_artifacts"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    artifact_type: Mapped[str]
    title: Mapped[str]
    version: Mapped[int] = mapped_column(Integer, default=1)
    content: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ReviewAction(Base):
    __tablename__ = "review_actions"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("proposal_artifacts.id"))
    reviewer_id: Mapped[str]
    action_type: Mapped[str]
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AgentRunLog(Base):
    __tablename__ = "agent_run_logs"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    run_id: Mapped[str] = mapped_column(index=True)
    user_id: Mapped[str]
    step_number: Mapped[int] = mapped_column(Integer)
    agent_action: Mapped[str]
    tool_name: Mapped[str | None]
    tool_input_json: Mapped[str | None] = mapped_column(Text)
    tool_output_json: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    user_id: Mapped[str]
    instruction: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(index=True)
    provider: Mapped[str]
    summary: Mapped[str] = mapped_column(Text, default="")
    outputs_json: Mapped[str | None] = mapped_column(Text)
    warnings_json: Mapped[str | None] = mapped_column(Text)
    pending_approval: Mapped[str | None] = mapped_column(Text)
    current_action: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
