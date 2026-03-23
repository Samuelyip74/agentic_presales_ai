from app.schemas.bom import BomGenerateRequest
from app.schemas.compliance import ComplianceBuildRequest
from app.schemas.proposal import ProposalDraftRequest
from app.schemas.requirement import RequirementExtractionRequest
from app.schemas.solution import SolutionGenerateRequest
from app.services.orchestration.models import ExecutionResult, WorkspaceState
from app.services.platform import PlatformService


class ActionExecutor:
    def __init__(self, platform: PlatformService):
        self.platform = platform

    def execute(self, action_name: str, instruction: str, state: WorkspaceState) -> ExecutionResult:
        if action_name == "search_web":
            results, diagnostics = self.platform.search_web_with_diagnostics(
                workspace_id=state.workspace_id,
                query=instruction,
            )
            return ExecutionResult(
                action=action_name,
                outputs={"web_findings": results},
                warnings=diagnostics["warnings"],
                summary={
                    "provider": diagnostics["provider"],
                    "count": diagnostics["count"],
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                },
            )

        if action_name == "search_product_catalog":
            vendor = self._infer_vendor(instruction)
            matches, diagnostics = self.platform.search_product_catalog_with_diagnostics(
                workspace_id=state.workspace_id,
                query=instruction,
                vendor=vendor,
                source_mode="hybrid",
            )
            return ExecutionResult(
                action=action_name,
                outputs={"product_matches": matches},
                warnings=diagnostics["warnings"],
                summary={
                    "provider": diagnostics["provider"],
                    "count": diagnostics["count"],
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                    "vendor": vendor,
                    "source_mode": "hybrid",
                },
            )

        if action_name == "extract_requirements":
            workspace_documents = self.platform.list_documents(state.workspace_id)
            extraction_text = instruction
            document_ids = None
            if workspace_documents:
                extraction_text = "\n".join(filter(None, [document.parsed_text for document in workspace_documents]))
                document_ids = [document.id for document in workspace_documents]
            requirements, diagnostics = self.platform.extract_requirements_with_diagnostics(
                RequirementExtractionRequest(workspace_id=state.workspace_id, text=extraction_text)
            )
            return ExecutionResult(
                action=action_name,
                outputs={"requirements": [item.model_dump() for item in requirements]},
                warnings=diagnostics["warnings"],
                summary={
                    "provider": diagnostics["provider"],
                    "count": len(requirements),
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                    "document_ids": document_ids,
                },
            )

        if action_name == "generate_solution_options":
            solutions, diagnostics = self.platform.generate_solution_options_with_diagnostics(
                SolutionGenerateRequest(workspace_id=state.workspace_id),
                extra_context={
                    "web_findings": state.context.get("web_findings", []),
                    "product_matches": state.context.get("product_matches", []),
                },
            )
            return ExecutionResult(
                action=action_name,
                outputs={"solutions": [item.model_dump() for item in solutions]},
                warnings=diagnostics["warnings"],
                summary={
                    "provider": diagnostics["provider"],
                    "count": len(solutions),
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                },
            )

        if action_name == "build_compliance_matrix":
            requirement_ids = [item["id"] for item in (state.context.get("requirements") or [])]
            solution_id = state.preferred_solution_id
            matrix, diagnostics = self.platform.build_compliance_matrix_with_diagnostics(
                ComplianceBuildRequest(
                    workspace_id=state.workspace_id,
                    solution_option_id=solution_id,
                    requirement_ids=requirement_ids,
                )
            )
            return ExecutionResult(
                action=action_name,
                outputs={"compliance": [item.model_dump() for item in matrix]},
                warnings=diagnostics["warnings"],
                summary={
                    "provider": diagnostics["provider"],
                    "count": len(matrix),
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                    "solution_option_id": solution_id,
                },
            )

        if action_name == "generate_bom":
            solution_id = state.preferred_solution_id
            bom = self.platform.generate_bom(
                BomGenerateRequest(workspace_id=state.workspace_id, solution_option_id=solution_id)
            )
            return ExecutionResult(
                action=action_name,
                outputs={"bom": [item.model_dump() for item in bom]},
                warnings=[],
                summary={
                    "provider": self.platform.provider_name(),
                    "count": len(bom),
                    "mode": "deterministic-local",
                    "solution_option_id": solution_id,
                },
            )

        if action_name == "draft_proposal_section":
            artifact, diagnostics = self.platform.draft_proposal_section_with_diagnostics(
                ProposalDraftRequest(
                    workspace_id=state.workspace_id,
                    section_name=self._select_section_name(instruction),
                    inputs={"instruction": instruction},
                )
            )
            return ExecutionResult(
                action=action_name,
                outputs={"proposal_artifact": artifact.model_dump()},
                warnings=diagnostics["warnings"],
                summary={
                    "provider": diagnostics["provider"],
                    "artifact_id": artifact.id,
                    "warnings": diagnostics["warnings"],
                    "confidence": diagnostics["confidence"],
                },
            )

        return ExecutionResult(
            action=action_name,
            outputs={},
            warnings=[f"No executor is registered for action '{action_name}'."],
            summary={"provider": self.platform.provider_name(), "count": 0},
        )

    def _select_section_name(self, instruction: str) -> str:
        lowered = instruction.lower()
        if "executive summary" in lowered:
            return "Executive Summary"
        if "scope of work" in lowered:
            return "Scope of Work"
        if "proposed solution" in lowered:
            return "Proposed Solution"
        return "Executive Summary"

    def _infer_vendor(self, instruction: str) -> str | None:
        lowered = instruction.lower()
        if "alcatel-lucent enterprise" in lowered or "alcatel lucent enterprise" in lowered or " ale " in f" {lowered} ":
            return "Alcatel-Lucent Enterprise"
        return None
