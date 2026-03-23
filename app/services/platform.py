import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from fastapi import UploadFile

from app.core.config import get_settings
from app.db.models import AgentRun, AgentRunLog, BomItem, ComplianceItem, Document, ProposalArtifact, Requirement, SolutionOption, Workspace
from app.schemas.agent import AgentRunAccepted, AgentRunCancelResponse, AgentRunLogRead, AgentRunResponse, AgentRunStatusRead
from app.schemas.bom import BomGenerateRequest, BomItemRead
from app.schemas.compliance import ComplianceBuildRequest, ComplianceItemRead
from app.schemas.document import DocumentCreate, DocumentRead, DocumentTextCreate
from app.schemas.proposal import ProposalArtifactRead, ProposalDraftRequest
from app.schemas.requirement import RequirementExtractionRequest, RequirementRead
from app.schemas.solution import SolutionGenerateRequest, SolutionOptionRead
from app.schemas.workspace import WorkspaceCreate, WorkspaceRead, WorkspaceUpdate
from app.services.tools import build_tool_registry


class PlatformService:
    def __init__(self, db: Session):
        self.db = db
        self.tools = build_tool_registry(db)
        self.settings = get_settings()

    def provider_name(self) -> str:
        return self.tools.provider_name()

    def create_workspace(self, payload: WorkspaceCreate) -> WorkspaceRead:
        workspace = Workspace(id=str(uuid4()), status="draft", **payload.model_dump())
        self.db.add(workspace)
        self.db.commit()
        self.db.refresh(workspace)
        return WorkspaceRead.model_validate(workspace)

    def list_workspaces(self) -> list[WorkspaceRead]:
        items = self.db.scalars(select(Workspace).order_by(Workspace.created_at.desc())).all()
        return [WorkspaceRead.model_validate(item) for item in items]

    def get_workspace(self, workspace_id: str) -> WorkspaceRead | None:
        item = self.db.get(Workspace, workspace_id)
        return WorkspaceRead.model_validate(item) if item else None

    def update_workspace(self, workspace_id: str, payload: WorkspaceUpdate) -> WorkspaceRead | None:
        workspace = self.db.get(Workspace, workspace_id)
        if not workspace:
            return None
        for key, value in payload.model_dump(exclude_none=True).items():
            setattr(workspace, key, value)
        self.db.add(workspace)
        self.db.commit()
        self.db.refresh(workspace)
        return WorkspaceRead.model_validate(workspace)

    def delete_workspace(self, workspace_id: str) -> bool:
        workspace = self.db.get(Workspace, workspace_id)
        if not workspace:
            return False

        self.db.execute(delete(AgentRun).where(AgentRun.workspace_id == workspace_id))
        self.db.execute(delete(AgentRunLog).where(AgentRunLog.workspace_id == workspace_id))
        self.db.execute(delete(BomItem).where(BomItem.workspace_id == workspace_id))
        self.db.execute(delete(ComplianceItem).where(ComplianceItem.workspace_id == workspace_id))
        self.db.execute(delete(ProposalArtifact).where(ProposalArtifact.workspace_id == workspace_id))
        self.db.execute(delete(SolutionOption).where(SolutionOption.workspace_id == workspace_id))
        self.db.execute(delete(Requirement).where(Requirement.workspace_id == workspace_id))
        self.db.execute(delete(Document).where(Document.workspace_id == workspace_id))
        self.db.execute(delete(Workspace).where(Workspace.id == workspace_id))
        self.db.commit()
        return True

    def add_document(self, payload: DocumentCreate) -> DocumentRead | None:
        if not self.db.get(Workspace, payload.workspace_id):
            return None
        result = self.tools.parse_document(payload.model_dump())
        document_payload = payload.model_dump()
        document_payload["parsed_text"] = result.data.get("parsed_text")
        document = Document(
            id=str(uuid4()),
            **document_payload,
        )
        self.db.add(document)
        self.db.commit()
        self.db.refresh(document)
        return DocumentRead.model_validate(document)

    def add_text_document(self, payload: DocumentTextCreate) -> DocumentRead | None:
        document_payload = DocumentCreate(
            workspace_id=payload.workspace_id,
            filename=payload.filename,
            document_type=payload.document_type,
            source=payload.source,
            parsed_text=payload.parsed_text,
            uploaded_by=payload.uploaded_by,
            storage_uri=None,
            metadata_json=json.dumps(
                {
                    "intake_mode": "text",
                    "character_count": len(payload.parsed_text or ""),
                }
            ),
        )
        return self.add_document(document_payload)

    async def add_uploaded_document(
        self,
        *,
        workspace_id: str,
        document_type: str,
        uploaded_by: str,
        upload: UploadFile | None,
        fallback_text: str = "",
    ) -> DocumentRead | None:
        if not self.db.get(Workspace, workspace_id):
            return None

        file_bytes = b""
        filename = "manual-entry.txt"
        content_type = "text/plain"
        storage_uri: str | None = None
        metadata: dict[str, str | int | bool] = {"intake_mode": "text"}

        if upload and upload.filename:
            file_bytes = await upload.read()
            filename = upload.filename
            content_type = upload.content_type or "application/octet-stream"
            storage_uri = self._store_uploaded_file(workspace_id, filename, file_bytes)
            metadata = {
                "intake_mode": "file",
                "content_type": content_type,
                "size_bytes": len(file_bytes),
                "stored": True,
            }

        parse_result = self.tools.parse_document(
            {
                "filename": filename,
                "parsed_text": fallback_text,
                "raw_bytes": file_bytes,
                "content_type": content_type,
            }
        )

        document_payload = DocumentCreate(
            workspace_id=workspace_id,
            filename=filename,
            document_type=document_type,
            source="upload" if upload and upload.filename else "manual-entry",
            storage_uri=storage_uri,
            parsed_text=parse_result.data.get("parsed_text"),
            uploaded_by=uploaded_by,
            metadata_json=json.dumps(
                {
                    **metadata,
                    "parse_status": parse_result.status,
                    "warnings": parse_result.warnings,
                    "confidence": parse_result.confidence,
                    "line_count": parse_result.data.get("line_count", 0),
                }
            ),
        )
        return self.add_document(document_payload)

    def list_documents(self, workspace_id: str) -> list[DocumentRead]:
        items = self.db.scalars(select(Document).where(Document.workspace_id == workspace_id)).all()
        return [DocumentRead.model_validate(item) for item in items]

    def get_document(self, document_id: str) -> DocumentRead | None:
        item = self.db.get(Document, document_id)
        return DocumentRead.model_validate(item) if item else None

    def delete_document(self, document_id: str) -> bool:
        document = self.db.get(Document, document_id)
        if not document:
            return False

        requirement_ids = [
            item.id
            for item in self.db.scalars(select(Requirement).where(Requirement.source_document_id == document_id)).all()
        ]
        if requirement_ids:
            self.db.execute(delete(ComplianceItem).where(ComplianceItem.requirement_id.in_(requirement_ids)))
            self.db.execute(delete(Requirement).where(Requirement.id.in_(requirement_ids)))
        self.db.execute(delete(Document).where(Document.id == document_id))
        self.db.commit()

        if document.storage_uri:
            path = Path(document.storage_uri)
            if path.exists():
                path.unlink()
        return True

    def extract_requirements(self, payload: RequirementExtractionRequest) -> list[RequirementRead]:
        requirements, _ = self.extract_requirements_with_diagnostics(payload)
        return requirements

    def extract_requirements_with_diagnostics(
        self, payload: RequirementExtractionRequest
    ) -> tuple[list[RequirementRead], dict]:
        text = payload.text
        document = None
        if payload.document_id and not text:
            document = self.db.get(Document, payload.document_id)
            text = document.parsed_text if document else ""
        context = self.build_workspace_context(
            payload.workspace_id,
            selected_document_ids=[payload.document_id] if payload.document_id else None,
        )
        result = self.tools.extract_requirements(
            {
                "text": text or "",
                "context": context,
                "document": self._document_context(document) if document else None,
            }
        )
        existing = {
            item.normalized_text
            for item in self.db.scalars(select(Requirement).where(Requirement.workspace_id == payload.workspace_id)).all()
            if item.normalized_text
        }
        created: list[Requirement] = []
        for item in result.data["requirements"]:
            if item["normalized_text"] in existing:
                continue
            req = Requirement(
                id=str(uuid4()),
                workspace_id=payload.workspace_id,
                source_document_id=payload.document_id,
                **item,
            )
            self.db.add(req)
            created.append(req)
            existing.add(item["normalized_text"])
        self.db.commit()
        for item in created:
            self.db.refresh(item)
        return (
            [RequirementRead.model_validate(item) for item in created],
            {
                "provider": self.provider_name(),
                "warnings": result.warnings,
                "confidence": result.confidence,
                "created_count": len(created),
            },
        )

    def list_requirements(self, workspace_id: str) -> list[RequirementRead]:
        items = self.db.scalars(select(Requirement).where(Requirement.workspace_id == workspace_id)).all()
        return [RequirementRead.model_validate(item) for item in items]

    def search_web_with_diagnostics(self, *, workspace_id: str, query: str) -> tuple[list[dict], dict]:
        result = self.tools.search_web({"workspace_id": workspace_id, "query": query, "max_results": 5})
        return (
            result.data.get("results", []),
            {
                "provider": self.provider_name(),
                "warnings": result.warnings,
                "confidence": result.confidence,
                "count": len(result.data.get("results", [])),
            },
        )

    def search_product_catalog_with_diagnostics(
        self,
        *,
        workspace_id: str,
        query: str,
        vendor: str | None = None,
        source_mode: str = "hybrid",
    ) -> tuple[list[dict], dict]:
        result = self.tools.search_product_catalog(
            {
                "workspace_id": workspace_id,
                "query": query,
                "vendor": vendor,
                "source_mode": source_mode,
            }
        )
        return (
            result.data.get("matches", []),
            {
                "provider": self.provider_name(),
                "warnings": result.warnings,
                "confidence": result.confidence,
                "count": len(result.data.get("matches", [])),
                "vendor": vendor,
                "source_mode": source_mode,
            },
        )

    def generate_solution_options(self, payload: SolutionGenerateRequest) -> list[SolutionOptionRead]:
        solutions, _ = self.generate_solution_options_with_diagnostics(payload)
        return solutions

    def generate_solution_options_with_diagnostics(
        self, payload: SolutionGenerateRequest, *, extra_context: dict | None = None
    ) -> tuple[list[SolutionOptionRead], dict]:
        tool_payload = payload.model_dump()
        tool_payload["context"] = self.build_workspace_context(payload.workspace_id)
        if extra_context:
            tool_payload["context"] = {**tool_payload["context"], **extra_context}
        result = self.tools.generate_solution_options(tool_payload)
        created: list[SolutionOption] = []
        for option in result.data["options"]:
            row = SolutionOption(
                id=str(uuid4()),
                workspace_id=payload.workspace_id,
                name=option["name"],
                summary=option["summary"],
                architecture_text=option["architecture_text"],
                assumptions_json=json.dumps(option["assumptions"]),
                exclusions_json=json.dumps(option["exclusions"]),
                strengths_json=json.dumps(option["strengths"]),
                weaknesses_json=json.dumps(option["weaknesses"]),
                risks_json=json.dumps(option["risks"]),
            )
            self.db.add(row)
            created.append(row)
        self.db.commit()
        for item in created:
            self.db.refresh(item)
        return (
            [SolutionOptionRead.model_validate(item) for item in created],
            {
                "provider": self.provider_name(),
                "warnings": result.warnings,
                "confidence": result.confidence,
                "created_count": len(created),
            },
        )

    def build_compliance_matrix(self, payload: ComplianceBuildRequest) -> list[ComplianceItemRead]:
        compliance, _ = self.build_compliance_matrix_with_diagnostics(payload)
        return compliance

    def build_compliance_matrix_with_diagnostics(
        self, payload: ComplianceBuildRequest
    ) -> tuple[list[ComplianceItemRead], dict]:
        requirements = payload.requirement_ids or [item.id for item in self.list_requirements(payload.workspace_id)]
        tool_payload = {
            "workspace_id": payload.workspace_id,
            "solution_option_id": payload.solution_option_id,
            "requirement_ids": requirements,
            "context": self.build_workspace_context(payload.workspace_id),
        }
        result = self.tools.build_compliance_matrix(
            tool_payload
        )
        created: list[ComplianceItem] = []
        for item in result.data["items"]:
            row = ComplianceItem(
                id=str(uuid4()),
                workspace_id=payload.workspace_id,
                solution_option_id=payload.solution_option_id,
                **item,
            )
            self.db.add(row)
            created.append(row)
        self.db.commit()
        for item in created:
            self.db.refresh(item)
        return (
            [ComplianceItemRead.model_validate(item) for item in created],
            {
                "provider": self.provider_name(),
                "warnings": result.warnings,
                "confidence": result.confidence,
                "created_count": len(created),
            },
        )

    def generate_bom(self, payload: BomGenerateRequest) -> list[BomItemRead]:
        result = self.tools.generate_bom(payload.model_dump())
        created: list[BomItem] = []
        for item in result.data["items"]:
            row = BomItem(
                id=str(uuid4()),
                workspace_id=payload.workspace_id,
                solution_option_id=payload.solution_option_id,
                **item,
            )
            self.db.add(row)
            created.append(row)
        self.db.commit()
        for item in created:
            self.db.refresh(item)
        return [BomItemRead.model_validate(item) for item in created]

    def draft_proposal_section(self, payload: ProposalDraftRequest) -> ProposalArtifactRead:
        artifact, _ = self.draft_proposal_section_with_diagnostics(payload)
        return artifact

    def draft_proposal_section_with_diagnostics(
        self, payload: ProposalDraftRequest
    ) -> tuple[ProposalArtifactRead, dict]:
        tool_payload = payload.model_dump()
        tool_payload["context"] = self.build_workspace_context(payload.workspace_id)
        result = self.tools.draft_proposal_section(tool_payload)
        artifact = ProposalArtifact(
            id=str(uuid4()),
            workspace_id=payload.workspace_id,
            artifact_type="proposal_section",
            title=payload.section_name,
            version=1,
            content=result.data["content"],
            created_by="system-user",
        )
        self.db.add(artifact)
        self.db.commit()
        self.db.refresh(artifact)
        return (
            ProposalArtifactRead.model_validate(artifact),
            {
                "provider": self.provider_name(),
                "warnings": result.warnings,
                "confidence": result.confidence,
                "artifact_id": artifact.id,
            },
        )

    def create_agent_log(
        self,
        *,
        workspace_id: str,
        run_id: str,
        user_id: str,
        step_number: int,
        action: str,
        tool_name: str | None,
        tool_input: dict | None,
        tool_output: dict | None,
        status: str,
    ) -> None:
        row = AgentRunLog(
            id=str(uuid4()),
            workspace_id=workspace_id,
            run_id=run_id,
            user_id=user_id,
            step_number=step_number,
            agent_action=action,
            tool_name=tool_name,
            tool_input_json=self._json_dump(tool_input) if tool_input is not None else None,
            tool_output_json=self._json_dump(tool_output) if tool_output is not None else None,
            status=status,
        )
        self.db.add(row)
        self.db.commit()

    def create_agent_run(self, *, workspace_id: str, user_id: str, instruction: str) -> AgentRunAccepted:
        row = AgentRun(
            id=str(uuid4()),
            workspace_id=workspace_id,
            user_id=user_id,
            instruction=instruction,
            status="queued",
            provider=self.provider_name(),
            summary="Run accepted and waiting to start.",
            outputs_json=json.dumps({}),
            warnings_json=json.dumps([]),
            current_action="Queued",
        )
        self.db.add(row)
        self.db.commit()
        return AgentRunAccepted(run_id=row.id, workspace_id=workspace_id, status=row.status)

    def update_agent_run(
        self,
        *,
        run_id: str,
        status: str | None = None,
        summary: str | None = None,
        provider: str | None = None,
        outputs: dict | None = None,
        warnings: list[str] | None = None,
        pending_approval: str | None = None,
        current_action: str | None = None,
        completed: bool = False,
    ) -> AgentRunStatusRead | None:
        row = self.db.get(AgentRun, run_id)
        if not row:
            return None
        if status is not None:
            row.status = status
        if summary is not None:
            row.summary = summary
        if provider is not None:
            row.provider = provider
        if outputs is not None:
            row.outputs_json = self._json_dump(outputs)
        if warnings is not None:
            row.warnings_json = self._json_dump(warnings)
        if pending_approval is not None:
            row.pending_approval = pending_approval
        if current_action is not None:
            row.current_action = current_action
        if completed:
            from app.db.models import utcnow

            row.completed_at = utcnow()
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return self._serialize_agent_run(row)

    def get_agent_run(self, run_id: str) -> AgentRunStatusRead | None:
        row = self.db.get(AgentRun, run_id)
        return self._serialize_agent_run(row) if row else None

    def get_latest_agent_run(self, workspace_id: str) -> AgentRunStatusRead | None:
        row = self.db.scalars(
            select(AgentRun).where(AgentRun.workspace_id == workspace_id).order_by(AgentRun.created_at.desc())
        ).first()
        return self._serialize_agent_run(row) if row else None

    def cancel_agent_run(self, run_id: str) -> AgentRunCancelResponse | None:
        row = self.db.get(AgentRun, run_id)
        if not row:
            return None
        if row.status in {"completed", "failed", "blocked", "cancelled"}:
            return AgentRunCancelResponse(
                run_id=row.id,
                workspace_id=row.workspace_id,
                status=row.status,
                summary=row.summary,
            )

        row.status = "cancel_requested"
        row.summary = "Cancellation requested. The agent will stop after the current step."
        row.current_action = "Stop requested"
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return AgentRunCancelResponse(
            run_id=row.id,
            workspace_id=row.workspace_id,
            status=row.status,
            summary=row.summary,
        )

    def list_agent_logs(self, workspace_id: str) -> list[AgentRunLogRead]:
        items = self.db.scalars(
            select(AgentRunLog).where(AgentRunLog.workspace_id == workspace_id).order_by(AgentRunLog.step_number.asc())
        ).all()
        return [AgentRunLogRead.model_validate(item) for item in items]

    def _serialize_agent_run(self, row: AgentRun) -> AgentRunStatusRead:
        outputs = json.loads(row.outputs_json) if row.outputs_json else {}
        warnings = json.loads(row.warnings_json) if row.warnings_json else []
        return AgentRunStatusRead(
            run_id=row.id,
            workspace_id=row.workspace_id,
            status=row.status,
            summary=row.summary,
            provider=row.provider,
            outputs=outputs,
            warnings=warnings,
            pending_approval=row.pending_approval,
            instruction=row.instruction,
            current_action=row.current_action,
            created_at=row.created_at,
            updated_at=row.updated_at,
            completed_at=row.completed_at,
        )

    def _json_dump(self, value: object) -> str:
        return json.dumps(value, default=self._json_default)

    def _json_default(self, value: object) -> object:
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return str(value)

    def build_workspace_context(self, workspace_id: str, selected_document_ids: list[str] | None = None) -> dict:
        workspace = self.db.get(Workspace, workspace_id)
        documents = self.db.scalars(select(Document).where(Document.workspace_id == workspace_id)).all()
        requirements = self.db.scalars(select(Requirement).where(Requirement.workspace_id == workspace_id)).all()
        solutions = self.db.scalars(select(SolutionOption).where(SolutionOption.workspace_id == workspace_id)).all()
        compliance_items = self.db.scalars(
            select(ComplianceItem).where(ComplianceItem.workspace_id == workspace_id)
        ).all()
        selected_ids = set(selected_document_ids or [])

        return {
            "workspace": {
                "id": workspace.id if workspace else workspace_id,
                "opportunity_id": workspace.opportunity_id if workspace else None,
                "name": workspace.name if workspace else None,
                "customer_name": workspace.customer_name if workspace else None,
                "industry": workspace.industry if workspace else None,
                "region": workspace.region if workspace else None,
                "due_date": workspace.due_date if workspace else None,
                "status": workspace.status if workspace else None,
            },
            "documents": [self._document_context(item, include_text=False) for item in documents[:8]],
            "selected_documents": [
                self._document_context(item, include_text=True) for item in documents if item.id in selected_ids
            ][:4],
            "requirements": [
                {
                    "id": item.id,
                    "category": item.category,
                    "text": item.text,
                    "mandatory_flag": item.mandatory_flag,
                    "priority": item.priority,
                    "source_reference": item.source_reference,
                }
                for item in requirements[:25]
            ],
            "solutions": [
                {
                    "id": item.id,
                    "name": item.name,
                    "summary": item.summary,
                    "architecture_text": item.architecture_text,
                }
                for item in solutions[:6]
            ],
            "compliance": [
                {
                    "requirement_id": item.requirement_id,
                    "solution_option_id": item.solution_option_id,
                    "compliance_status": item.compliance_status,
                }
                for item in compliance_items[:25]
            ],
        }

    def _document_context(self, document: Document | None, *, include_text: bool = True) -> dict | None:
        if not document:
            return None
        preview = (document.parsed_text or "")[:4000] if include_text else None
        return {
            "id": document.id,
            "filename": document.filename,
            "document_type": document.document_type,
            "source": document.source,
            "uploaded_at": document.uploaded_at.isoformat() if document.uploaded_at else None,
            "parsed_text_preview": preview,
        }

    def _store_uploaded_file(self, workspace_id: str, filename: str, content: bytes) -> str:
        safe_name = Path(filename).name
        target_dir = Path(self.settings.document_storage_dir) / workspace_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / f"{uuid4()}_{safe_name}"
        target_path.write_bytes(content)
        return str(target_path)
