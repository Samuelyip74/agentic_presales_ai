from dataclasses import dataclass, field


@dataclass(slots=True)
class ToolCapability:
    name: str
    description: str
    produces: list[str]
    requires: list[str] = field(default_factory=list)
    approval_action: str | None = None


@dataclass(slots=True)
class TaskPlan:
    intent: str
    desired_outputs: list[str]
    ordered_actions: list[str]
    notes: list[str] = field(default_factory=list)
    force_actions: list[str] = field(default_factory=list)


@dataclass(slots=True)
class WorkspaceState:
    workspace_id: str
    provider: str
    context: dict
    outputs_available: set[str]
    documents_count: int
    requirements_count: int
    solutions_count: int
    compliance_count: int
    bom_count: int
    proposal_count: int

    def has_output(self, output_name: str) -> bool:
        return output_name in self.outputs_available

    @property
    def preferred_solution_id(self) -> str | None:
        solutions = self.context.get("solutions") or []
        if not solutions:
            return None
        return solutions[-1].get("id")


@dataclass(slots=True)
class ExecutionResult:
    action: str
    outputs: dict
    warnings: list[str]
    summary: dict
