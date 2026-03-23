from app.services.approvals import ApprovalService
from app.services.orchestration.models import ToolCapability


class OrchestrationPolicy:
    def __init__(self, approvals: ApprovalService, *, max_steps: int = 8):
        self.approvals = approvals
        self.max_steps = max_steps

    def approval_required(self, capability: ToolCapability, approval_flags: dict[str, bool]) -> str | None:
        if not capability.approval_action:
            return None
        return self.approvals.check(capability.approval_action, approval_flags)

    def should_stop(self, *, step_count: int, pending_action: str | None) -> bool:
        if step_count >= self.max_steps:
            return True
        return pending_action is None
