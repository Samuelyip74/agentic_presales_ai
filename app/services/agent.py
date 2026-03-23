from uuid import uuid4

from sqlalchemy.orm import Session

from app.schemas.agent import AgentRunRequest, AgentRunResponse
from app.schemas.bom import BomGenerateRequest
from app.schemas.compliance import ComplianceBuildRequest
from app.schemas.proposal import ProposalDraftRequest
from app.schemas.requirement import RequirementExtractionRequest
from app.schemas.solution import SolutionGenerateRequest
from app.services.approvals import ApprovalService
from app.services.platform import PlatformService
from app.services.tools.base import ToolRegistry


class AgentOrchestrator:
    def __init__(
        self,
        *,
        db: Session,
        platform: PlatformService,
        tools: ToolRegistry,
        approvals: ApprovalService,
    ):
        self.db = db
        self.platform = platform
        self.tools = tools
        self.approvals = approvals

    def run(self, payload: AgentRunRequest) -> AgentRunResponse:
        run_id = str(uuid4())
        instruction = payload.instruction.lower()
        outputs: dict = {}
        warnings: list[str] = []
        provider = self.tools.provider_name()
        step_number = 1
        context = self.platform.build_workspace_context(payload.workspace_id)

        self.platform.create_agent_log(
            workspace_id=payload.workspace_id,
            run_id=run_id,
            user_id=payload.user_id,
            step_number=step_number,
            action="Interpret user task",
            tool_name=None,
            tool_input={
                "instruction": payload.instruction,
                "provider": provider,
                "workspace_context": {
                    "document_count": len(context["documents"]),
                    "requirement_count": len(context["requirements"]),
                    "solution_count": len(context["solutions"]),
                },
            },
            tool_output={"provider": provider},
            status="success",
        )
        step_number += 1

        if "crm" in instruction:
            pending = self.approvals.check("update_crm_note", payload.approval_flags)
            if pending:
                self.platform.create_agent_log(
                    workspace_id=payload.workspace_id,
                    run_id=run_id,
                    user_id=payload.user_id,
                    step_number=step_number,
                    action="Approval required",
                    tool_name="update_crm_note",
                    tool_input={},
                    tool_output={"message": pending},
                    status="blocked",
                )
                return AgentRunResponse(
                    run_id=run_id,
                    workspace_id=payload.workspace_id,
                    status="blocked",
                    summary="User approval required before protected action can continue.",
                    provider=provider,
                    outputs=outputs,
                    warnings=warnings,
                    pending_approval=pending,
                )

        if any(keyword in instruction for keyword in ["requirement", "extract", "summarize"]):
            workspace_documents = self.platform.list_documents(payload.workspace_id)
            extraction_text = payload.instruction
            document_ids = None
            if workspace_documents:
                extraction_text = "\n".join(filter(None, [document.parsed_text for document in workspace_documents]))
                document_ids = [document.id for document in workspace_documents]
            requirements, diagnostics = self.platform.extract_requirements_with_diagnostics(
                RequirementExtractionRequest(workspace_id=payload.workspace_id, text=extraction_text)
            )
            outputs["requirements"] = [item.model_dump() for item in requirements]
            warnings.extend(diagnostics["warnings"])
            self.platform.create_agent_log(
                workspace_id=payload.workspace_id,
                run_id=run_id,
                user_id=payload.user_id,
                step_number=step_number,
                action="Extract requirements",
                tool_name="extract_requirements",
                tool_input={
                    "provider": diagnostics["provider"],
                    "text_preview": extraction_text[:500],
                    "document_ids": document_ids,
                    "context_summary": {
                        "documents": len(context["documents"]),
                        "selected_documents": len(context["selected_documents"]),
                    },
                },
                tool_output={
                    "count": len(requirements),
                    "provider": diagnostics["provider"],
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                },
                status="success",
            )
            step_number += 1

        if "solution" in instruction or "option" in instruction:
            solutions, diagnostics = self.platform.generate_solution_options_with_diagnostics(
                SolutionGenerateRequest(workspace_id=payload.workspace_id)
            )
            outputs["solutions"] = [item.model_dump() for item in solutions]
            warnings.extend(diagnostics["warnings"])
            self.platform.create_agent_log(
                workspace_id=payload.workspace_id,
                run_id=run_id,
                user_id=payload.user_id,
                step_number=step_number,
                action="Generate solution options",
                tool_name="generate_solution_options",
                tool_input={
                    "workspace_id": payload.workspace_id,
                    "provider": diagnostics["provider"],
                    "context_summary": {
                        "requirements": len(self.platform.list_requirements(payload.workspace_id)),
                        "documents": len(self.platform.list_documents(payload.workspace_id)),
                    },
                },
                tool_output={
                    "count": len(solutions),
                    "provider": diagnostics["provider"],
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                },
                status="success",
            )
            step_number += 1

        if "compliance" in instruction:
            requirements = outputs.get("requirements") or [
                item.model_dump() for item in self.platform.list_requirements(payload.workspace_id)
            ]
            solutions = outputs.get("solutions") or [
                item.model_dump()
                for item in self.platform.generate_solution_options(
                    SolutionGenerateRequest(workspace_id=payload.workspace_id)
                )
            ]
            matrix, diagnostics = self.platform.build_compliance_matrix_with_diagnostics(
                ComplianceBuildRequest(
                    workspace_id=payload.workspace_id,
                    solution_option_id=solutions[0]["id"],
                    requirement_ids=[item["id"] for item in requirements],
                )
            )
            outputs["compliance"] = [item.model_dump() for item in matrix]
            warnings.extend(diagnostics["warnings"])
            self.platform.create_agent_log(
                workspace_id=payload.workspace_id,
                run_id=run_id,
                user_id=payload.user_id,
                step_number=step_number,
                action="Build compliance matrix",
                tool_name="build_compliance_matrix",
                tool_input={
                    "workspace_id": payload.workspace_id,
                    "solution_option_id": solutions[0]["id"],
                    "provider": diagnostics["provider"],
                    "requirement_count": len(requirements),
                },
                tool_output={
                    "count": len(matrix),
                    "provider": diagnostics["provider"],
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                },
                status="success",
            )
            step_number += 1

        if "bom" in instruction:
            if not outputs.get("solutions"):
                generated_solutions, diagnostics = self.platform.generate_solution_options_with_diagnostics(
                    SolutionGenerateRequest(workspace_id=payload.workspace_id)
                )
                outputs["solutions"] = [item.model_dump() for item in generated_solutions]
                warnings.extend(diagnostics["warnings"])
            # BOM generation depends on a chosen solution option; for v1 we use the first generated option.
            bom = self.platform.generate_bom(
                BomGenerateRequest(
                    workspace_id=payload.workspace_id,
                    solution_option_id=outputs["solutions"][0]["id"],
                )
            )
            outputs["bom"] = [item.model_dump() for item in bom]
            self.platform.create_agent_log(
                workspace_id=payload.workspace_id,
                run_id=run_id,
                user_id=payload.user_id,
                step_number=step_number,
                action="Generate BOM",
                tool_name="generate_bom",
                tool_input={"workspace_id": payload.workspace_id, "provider": self.platform.provider_name()},
                tool_output={"count": len(bom), "provider": self.platform.provider_name(), "mode": "deterministic-local"},
                status="success",
            )
            step_number += 1

        if "proposal" in instruction or "executive summary" in instruction:
            artifact, diagnostics = self.platform.draft_proposal_section_with_diagnostics(
                ProposalDraftRequest(
                    workspace_id=payload.workspace_id,
                    section_name="Executive Summary",
                    inputs={"instruction": payload.instruction},
                )
            )
            outputs["proposal_artifact"] = artifact.model_dump()
            warnings.extend(diagnostics["warnings"])
            self.platform.create_agent_log(
                workspace_id=payload.workspace_id,
                run_id=run_id,
                user_id=payload.user_id,
                step_number=step_number,
                action="Draft proposal section",
                tool_name="draft_proposal_section",
                tool_input={
                    "section_name": "Executive Summary",
                    "provider": diagnostics["provider"],
                    "context_summary": {
                        "requirements": len(self.platform.list_requirements(payload.workspace_id)),
                        "solutions": len(outputs.get("solutions") or []),
                        "compliance_items": len(outputs.get("compliance") or []),
                    },
                },
                tool_output={
                    "artifact_id": artifact.id,
                    "provider": diagnostics["provider"],
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                },
                status="success",
            )
            step_number += 1

        summary = "Task completed with grounded workflow outputs."
        if not outputs:
            summary = "Instruction captured. No matching workflow branch was triggered."
        elif warnings:
            summary = "Task completed with grounded workflow outputs and some provider fallbacks."

        return AgentRunResponse(
            run_id=run_id,
            workspace_id=payload.workspace_id,
            status="completed",
            summary=summary,
            provider=provider,
            outputs=outputs,
            warnings=warnings,
        )
