from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import BomItem, ProposalArtifact
from app.schemas.agent import AgentRunRequest, AgentRunResponse
from app.services.approvals import ApprovalService
from app.services.orchestration.executor import ActionExecutor
from app.services.orchestration.models import TaskPlan, ToolCapability, WorkspaceState
from app.services.orchestration.planner import TaskPlanner
from app.services.orchestration.policies import OrchestrationPolicy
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
        self.capabilities = [
            ToolCapability(
                name="search_web",
                description="Search the public web for current external information relevant to the user's request.",
                produces=["web_findings"],
            ),
            ToolCapability(
                name="search_product_catalog",
                description="Search a structured product catalog for vendor and product matches relevant to the request.",
                produces=["product_matches"],
            ),
            ToolCapability(
                name="extract_requirements",
                description="Extract structured requirements from uploaded customer documents or provided text.",
                produces=["requirements"],
            ),
            ToolCapability(
                name="generate_solution_options",
                description="Generate solution options based on extracted requirements and workspace context.",
                produces=["solutions"],
                requires=["requirements"],
            ),
            ToolCapability(
                name="build_compliance_matrix",
                description="Build a compliance matrix grounded in requirements, solution options, and evidence.",
                produces=["compliance"],
                requires=["requirements", "solutions"],
            ),
            ToolCapability(
                name="generate_bom",
                description="Generate a draft BOM from the preferred solution option.",
                produces=["bom"],
                requires=["solutions"],
            ),
            ToolCapability(
                name="draft_proposal_section",
                description="Draft a proposal section grounded in workspace requirements, solutions, and compliance context.",
                produces=["proposal_artifact"],
                requires=["requirements"],
            ),
        ]
        self.planner = TaskPlanner(self.capabilities, self.tools.provider_name())
        self.policy = OrchestrationPolicy(self.approvals)
        self.executor = ActionExecutor(self.platform)

    def run(self, payload: AgentRunRequest, *, run_id: str | None = None) -> AgentRunResponse:
        run_id = run_id or str(uuid4())
        outputs: dict = {}
        warnings: list[str] = []
        provider = self.tools.provider_name()
        step_number = 1
        state = self._build_state(payload.workspace_id)
        completed_actions: set[str] = set()
        if self._is_cancelled(run_id):
            return self._build_cancelled_response(
                payload=payload,
                run_id=run_id,
                outputs=outputs,
                warnings=warnings,
                provider=provider,
            )
        self.platform.update_agent_run(
            run_id=run_id,
            status="running",
            summary="Planner is analyzing the task.",
            provider=provider,
            outputs=outputs,
            warnings=warnings,
            current_action="Interpret user task",
        )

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
                    "document_count": state.documents_count,
                    "requirement_count": state.requirements_count,
                    "solution_count": state.solutions_count,
                },
            },
            tool_output={"provider": provider},
            status="success",
        )
        step_number += 1

        if self._is_cancelled(run_id):
            return self._build_cancelled_response(
                payload=payload,
                run_id=run_id,
                outputs=outputs,
                warnings=warnings,
                provider=provider,
            )

        plan = self.planner.create_plan(payload.instruction, state)
        self.platform.update_agent_run(
            run_id=run_id,
            status="running",
            summary="Task plan created. Preparing execution.",
            provider=provider,
            outputs=outputs,
            warnings=warnings,
            current_action="Create task plan",
        )
        self.platform.create_agent_log(
            workspace_id=payload.workspace_id,
            run_id=run_id,
            user_id=payload.user_id,
            step_number=step_number,
            action="Create task plan",
            tool_name="task_planner",
            tool_input={
                "instruction": payload.instruction,
                "available_capabilities": [item.name for item in self.capabilities],
            },
            tool_output={
                "intent": plan.intent,
                "desired_outputs": plan.desired_outputs,
                "ordered_actions": plan.ordered_actions,
                "notes": plan.notes,
                "force_actions": plan.force_actions,
                "provider": provider,
            },
            status="success",
        )
        step_number += 1

        if self._is_cancelled(run_id):
            return self._build_cancelled_response(
                payload=payload,
                run_id=run_id,
                outputs=outputs,
                warnings=warnings,
                provider=provider,
            )

        approval_message = self._handle_global_approvals(plan, payload, run_id, step_number)
        if approval_message:
            self.platform.update_agent_run(
                run_id=run_id,
                status="blocked",
                summary="User approval required before protected action can continue.",
                provider=provider,
                outputs=outputs,
                warnings=warnings,
                pending_approval=approval_message,
                current_action="Approval required",
            )
            return AgentRunResponse(
                run_id=run_id,
                workspace_id=payload.workspace_id,
                status="blocked",
                summary="User approval required before protected action can continue.",
                provider=provider,
                outputs=outputs,
                warnings=warnings,
                pending_approval=approval_message,
            )

        while True:
            if self._is_cancelled(run_id):
                return self._build_cancelled_response(
                    payload=payload,
                    run_id=run_id,
                    outputs=outputs,
                    warnings=warnings,
                    provider=provider,
                )
            next_action = self.planner.next_action(plan, state, completed_actions)
            if self.policy.should_stop(step_count=step_number, pending_action=next_action):
                break

            capability = self._get_capability(next_action)
            pending = self.policy.approval_required(capability, payload.approval_flags)
            if pending:
                self.platform.create_agent_log(
                    workspace_id=payload.workspace_id,
                    run_id=run_id,
                    user_id=payload.user_id,
                    step_number=step_number,
                    action="Approval required",
                    tool_name=capability.name,
                    tool_input={"provider": provider},
                    tool_output={"message": pending},
                    status="blocked",
                )
                self.platform.update_agent_run(
                    run_id=run_id,
                    status="blocked",
                    summary="User approval required before protected action can continue.",
                    provider=provider,
                    outputs=outputs,
                    warnings=warnings,
                    pending_approval=pending,
                    current_action="Approval required",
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

            self.platform.update_agent_run(
                run_id=run_id,
                status="running",
                summary=f"{self._humanize_action(next_action)} in progress.",
                provider=provider,
                outputs=outputs,
                warnings=warnings,
                current_action=self._humanize_action(next_action),
            )
            result = self.executor.execute(next_action, payload.instruction, state)
            completed_actions.add(next_action)
            warnings.extend(result.warnings)
            outputs.update(result.outputs)
            if self._is_cancelled(run_id):
                self.platform.create_agent_log(
                    workspace_id=payload.workspace_id,
                    run_id=run_id,
                    user_id=payload.user_id,
                    step_number=step_number,
                    action="Cancel run",
                    tool_name=None,
                    tool_input={"provider": provider},
                    tool_output={"message": "Cancellation requested while the current step was executing."},
                    status="cancelled",
                )
                return self._build_cancelled_response(
                    payload=payload,
                    run_id=run_id,
                    outputs=outputs,
                    warnings=warnings,
                    provider=provider,
                )
            self.platform.create_agent_log(
                workspace_id=payload.workspace_id,
                run_id=run_id,
                user_id=payload.user_id,
                step_number=step_number,
                action=self._humanize_action(next_action),
                tool_name=next_action,
                tool_input={
                    "provider": provider,
                    "plan_intent": plan.intent,
                    "state_before": {
                        "documents_count": state.documents_count,
                        "requirements_count": state.requirements_count,
                        "solutions_count": state.solutions_count,
                        "compliance_count": state.compliance_count,
                        "bom_count": state.bom_count,
                        "proposal_count": state.proposal_count,
                    },
                },
                tool_output=result.summary,
                status="success",
            )
            step_number += 1
            state = self._build_state(payload.workspace_id, transient_outputs=outputs)
            self.platform.update_agent_run(
                run_id=run_id,
                status="running",
                summary=f"{self._humanize_action(next_action)} completed.",
                provider=provider,
                outputs=outputs,
                warnings=warnings,
                current_action=self._humanize_action(next_action),
            )

        summary = "Task completed with grounded workflow outputs."
        if not outputs:
            summary = (
                "The planner created a plan, but no new step was executed. "
                "The requested outputs may already exist in the workspace, or the task needs additional supporting tools."
            )
        elif warnings:
            summary = "Task completed with grounded workflow outputs and some provider fallbacks."

        response = AgentRunResponse(
            run_id=run_id,
            workspace_id=payload.workspace_id,
            status="completed",
            summary=summary,
            provider=provider,
            outputs=outputs,
            warnings=warnings,
            instruction=payload.instruction,
        )
        self.platform.update_agent_run(
            run_id=run_id,
            status=response.status,
            summary=response.summary,
            provider=response.provider,
            outputs=response.outputs,
            warnings=response.warnings,
            current_action="Completed",
            completed=True,
        )
        return response

    def _is_cancelled(self, run_id: str) -> bool:
        run = self.platform.get_agent_run(run_id)
        return bool(run and run.status == "cancel_requested")

    def _build_cancelled_response(
        self,
        *,
        payload: AgentRunRequest,
        run_id: str,
        outputs: dict,
        warnings: list[str],
        provider: str,
    ) -> AgentRunResponse:
        summary = "Run cancelled by user."
        response = AgentRunResponse(
            run_id=run_id,
            workspace_id=payload.workspace_id,
            status="cancelled",
            summary=summary,
            provider=provider,
            outputs=outputs,
            warnings=warnings,
            instruction=payload.instruction,
            current_action="Cancelled",
        )
        self.platform.update_agent_run(
            run_id=run_id,
            status=response.status,
            summary=response.summary,
            provider=response.provider,
            outputs=response.outputs,
            warnings=response.warnings,
            current_action="Cancelled",
            completed=True,
        )
        return response

    def _build_state(self, workspace_id: str, transient_outputs: dict | None = None) -> WorkspaceState:
        context = self.platform.build_workspace_context(workspace_id)
        bom_count = self.db.scalar(select(func.count()).select_from(BomItem).where(BomItem.workspace_id == workspace_id)) or 0
        proposal_count = self.db.scalar(
            select(func.count()).select_from(ProposalArtifact).where(ProposalArtifact.workspace_id == workspace_id)
        ) or 0
        outputs_available: set[str] = set()
        if context.get("documents"):
            outputs_available.add("documents")
        if transient_outputs and transient_outputs.get("web_findings"):
            outputs_available.add("web_findings")
        if transient_outputs and transient_outputs.get("product_matches"):
            outputs_available.add("product_matches")
        if context.get("requirements"):
            outputs_available.add("requirements")
        if context.get("solutions"):
            outputs_available.add("solutions")
        if context.get("compliance"):
            outputs_available.add("compliance")
        if bom_count:
            outputs_available.add("bom")
        if proposal_count:
            outputs_available.add("proposal_artifact")
        merged_context = dict(context)
        if transient_outputs and transient_outputs.get("web_findings"):
            merged_context["web_findings"] = transient_outputs["web_findings"]
        if transient_outputs and transient_outputs.get("product_matches"):
            merged_context["product_matches"] = transient_outputs["product_matches"]
        return WorkspaceState(
            workspace_id=workspace_id,
            provider=self.tools.provider_name(),
            context=merged_context,
            outputs_available=outputs_available,
            documents_count=len(context.get("documents") or []),
            requirements_count=len(context.get("requirements") or []),
            solutions_count=len(context.get("solutions") or []),
            compliance_count=len(context.get("compliance") or []),
            bom_count=bom_count,
            proposal_count=proposal_count,
        )

    def _get_capability(self, action_name: str) -> ToolCapability:
        for capability in self.capabilities:
            if capability.name == action_name:
                return capability
        raise KeyError(f"Unknown capability: {action_name}")

    def _humanize_action(self, action_name: str) -> str:
        return {
            "search_web": "Search web",
            "search_product_catalog": "Search product catalog",
            "extract_requirements": "Extract requirements",
            "generate_solution_options": "Generate solution options",
            "build_compliance_matrix": "Build compliance matrix",
            "generate_bom": "Generate BOM",
            "draft_proposal_section": "Draft proposal section",
        }.get(action_name, action_name)

    def _handle_global_approvals(
        self,
        plan: TaskPlan,
        payload: AgentRunRequest,
        run_id: str,
        step_number: int,
    ) -> str | None:
        if "crm" not in payload.instruction.lower():
            return None
        pending = self.approvals.check("update_crm_note", payload.approval_flags)
        if pending:
            self.platform.create_agent_log(
                workspace_id=payload.workspace_id,
                run_id=run_id,
                user_id=payload.user_id,
                step_number=step_number,
                action="Approval required",
                tool_name="update_crm_note",
                tool_input={"plan_intent": plan.intent},
                tool_output={"message": pending},
                status="blocked",
            )
        return pending
