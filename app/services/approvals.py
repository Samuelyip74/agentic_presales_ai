class ApprovalService:
    protected_actions = {
        "update_crm_note": "CRM write-back requires explicit approval.",
        "draft_email": "Email generation for outbound action requires explicit approval.",
        "estimate_budgetary_price": "Pricing release requires explicit approval.",
        "export_docx": "Proposal publishing/export requires explicit approval.",
    }

    def check(self, action: str, approval_flags: dict[str, bool]) -> str | None:
        if action in self.protected_actions and not approval_flags.get(action, False):
            return self.protected_actions[action]
        return None
