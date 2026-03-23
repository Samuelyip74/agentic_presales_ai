import json

from openai import OpenAI

from app.core.config import get_settings
from app.services.orchestration.models import TaskPlan, ToolCapability, WorkspaceState


class TaskPlanner:
    def __init__(self, capabilities: list[ToolCapability], provider_name: str):
        self.capabilities = capabilities
        self.provider_name = provider_name
        self.settings = get_settings()
        self.client = (
            OpenAI(api_key=self.settings.openai_api_key)
            if self.provider_name == "openai" and self.settings.openai_api_key
            else None
        )
        self.capability_map = {capability.name: capability for capability in capabilities}
        self.output_to_action = {
            output: capability.name
            for capability in capabilities
            for output in capability.produces
        }

    def create_plan(self, instruction: str, state: WorkspaceState) -> TaskPlan:
        if self.client:
            try:
                return self._plan_with_openai(instruction, state)
            except Exception:
                pass
        return self._plan_with_local_fallback(instruction, state)

    def next_action(self, plan: TaskPlan, state: WorkspaceState, completed_actions: set[str]) -> str | None:
        for action_name in plan.ordered_actions:
            pending = self._resolve_action(
                action_name,
                state,
                completed_actions,
                seen=set(),
                force=action_name in plan.force_actions,
            )
            if pending:
                return pending

        for output_name in plan.desired_outputs:
            if state.has_output(output_name):
                continue
            action_name = self.output_to_action.get(output_name)
            if not action_name:
                continue
            pending = self._resolve_action(action_name, state, completed_actions, seen=set(), force=False)
            if pending:
                return pending
        return None

    def _resolve_action(
        self,
        action_name: str,
        state: WorkspaceState,
        completed_actions: set[str],
        seen: set[str],
        force: bool,
    ) -> str | None:
        if action_name in seen:
            return None
        seen.add(action_name)
        capability = self.capability_map.get(action_name)
        if not capability:
            return None
        if action_name in completed_actions:
            return None
        for required_output in capability.requires:
            if state.has_output(required_output):
                continue
            prerequisite_action = self.output_to_action.get(required_output)
            if prerequisite_action:
                pending = self._resolve_action(prerequisite_action, state, completed_actions, seen, force=False)
                if pending:
                    return pending
        if not force and all(state.has_output(output) for output in capability.produces):
            return None
        return action_name

    def _plan_with_openai(self, instruction: str, state: WorkspaceState) -> TaskPlan:
        response = self.client.responses.create(
            model=self.settings.openai_model,
            reasoning={"effort": self.settings.openai_reasoning_effort},
            input=[
                {
                    "role": "developer",
                    "content": (
                        "You are a presales orchestration planner. Return valid JSON only. "
                        "Choose from the allowed actions and desired outputs. "
                        "Plan the smallest grounded sequence that can satisfy the user's request. "
                        "If the user asks to search, recommend, propose, compare, evaluate, or refresh vendor-specific options, include force_actions for the actions that should rerun even if prior outputs already exist."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Create a task plan for this instruction.\n"
                        f"Instruction: {instruction}\n"
                        f"Workspace state: {json.dumps(self._state_summary(state), ensure_ascii=True)}\n"
                        f"Capabilities: {json.dumps([self._capability_summary(item) for item in self.capabilities], ensure_ascii=True)}\n"
                        "Return JSON with intent, desired_outputs, ordered_actions, and notes."
                    ),
                },
            ],
            text={"format": {"type": "json_object"}},
        )
        payload = json.loads((response.output_text or "").strip() or "{}")
        return self._normalize_plan(payload, instruction, state)

    def _plan_with_local_fallback(self, instruction: str, state: WorkspaceState) -> TaskPlan:
        lowered = instruction.lower()
        desired_outputs: list[str] = []
        output_phrases = {
            "web_findings": ["search", "find", "latest", "current", "vendor", "product", "internet", "web"],
            "product_matches": ["vendor", "product", "catalog", "sku", "recommend", "alcatel", "lucent", "enterprise"],
            "requirements": ["requirement", "extract", "summary", "summarize", "intake", "analyze"],
            "solutions": ["solution", "option", "architecture", "design"],
            "compliance": ["compliance", "comply", "matrix"],
            "bom": ["bom", "bill of materials", "bill-of-materials"],
            "proposal_artifact": ["proposal", "executive summary", "draft", "response section"],
        }
        for output_name, phrases in output_phrases.items():
            if any(phrase in lowered for phrase in phrases):
                desired_outputs.append(output_name)

        if any(phrase in lowered for phrase in ["bid package", "presales package", "response package", "full package"]):
            desired_outputs = ["requirements", "solutions", "compliance", "bom", "proposal_artifact"]

        if not desired_outputs:
            desired_outputs = ["requirements"] if state.documents_count else []

        ordered_actions = []
        for output_name in desired_outputs:
            action_name = self.output_to_action.get(output_name)
            if action_name and action_name not in ordered_actions:
                ordered_actions.append(action_name)

        return TaskPlan(
            intent=instruction.strip() or "user task",
            desired_outputs=desired_outputs,
            ordered_actions=ordered_actions,
            notes=["planner-mode: local", "local-fallback-planner"],
            force_actions=self._infer_force_actions(instruction, ordered_actions),
        )

    def _normalize_plan(self, payload: dict, instruction: str, state: WorkspaceState) -> TaskPlan:
        desired_outputs = []
        for output in (payload.get("desired_outputs") or []):
            normalized_output = self._normalize_output_name(output)
            if normalized_output and normalized_output in self.output_to_action:
                desired_outputs.append(normalized_output)
        ordered_actions = []
        for action in (payload.get("ordered_actions") or payload.get("actions") or []):
            normalized_action = self._normalize_action_name(action)
            if normalized_action and normalized_action in self.capability_map:
                ordered_actions.append(normalized_action)
        if not desired_outputs and not ordered_actions:
            return self._plan_with_local_fallback(instruction, state)
        if not desired_outputs:
            desired_outputs = [
                produced
                for action_name in ordered_actions
                for produced in self.capability_map[action_name].produces
            ]
        return TaskPlan(
            intent=str(payload.get("intent") or instruction).strip(),
            desired_outputs=list(dict.fromkeys(desired_outputs)),
            ordered_actions=list(dict.fromkeys(ordered_actions)),
            notes=["planner-mode: openai", *self._normalize_notes(payload.get("notes"))],
            force_actions=self._normalize_force_actions(payload, instruction, ordered_actions),
        )

    def _normalize_action_name(self, value) -> str | None:
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, dict):
            for key in ("name", "action", "tool", "tool_name", "step"):
                candidate = value.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    return candidate.strip()
        return None

    def _normalize_output_name(self, value) -> str | None:
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, dict):
            for key in ("name", "output", "artifact", "result"):
                candidate = value.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    return candidate.strip()
        return None

    def _normalize_notes(self, value) -> list[str]:
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        return []

    def _normalize_force_actions(self, payload: dict, instruction: str, ordered_actions: list[str]) -> list[str]:
        requested = payload.get("force_actions") or payload.get("rerun_actions") or []
        normalized = []
        for action in requested:
            action_name = self._normalize_action_name(action)
            if action_name and action_name in self.capability_map:
                normalized.append(action_name)
        if normalized:
            return list(dict.fromkeys(normalized))
        return self._infer_force_actions(instruction, ordered_actions)

    def _infer_force_actions(self, instruction: str, ordered_actions: list[str]) -> list[str]:
        lowered = instruction.lower()
        refresh_terms = ["search", "find", "latest", "current", "recommend", "propose", "compare", "evaluate"]
        if any(term in lowered for term in refresh_terms):
            return ordered_actions
        return []

    def _state_summary(self, state: WorkspaceState) -> dict:
        return {
            "workspace_id": state.workspace_id,
            "provider": state.provider,
            "documents_count": state.documents_count,
            "requirements_count": state.requirements_count,
            "solutions_count": state.solutions_count,
            "compliance_count": state.compliance_count,
            "bom_count": state.bom_count,
            "proposal_count": state.proposal_count,
            "outputs_available": sorted(state.outputs_available),
        }

    def _capability_summary(self, capability: ToolCapability) -> dict:
        return {
            "name": capability.name,
            "description": capability.description,
            "produces": capability.produces,
            "requires": capability.requires,
        }
