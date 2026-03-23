from app.schemas.common import EvidenceRef, ToolResult


class MockToolRegistry:
    def parse_document(self, payload: dict) -> ToolResult:
        parsed_text = payload.get("parsed_text") or f"Parsed content for {payload['filename']}"
        return ToolResult(status="success", data={"parsed_text": parsed_text}, confidence=0.92)

    def extract_requirements(self, payload: dict) -> ToolResult:
        text = payload.get("text", "")
        requirements = [
            {
                "source_reference": "Section 1.1",
                "category": "technical",
                "text": "The solution shall support role-based access control.",
                "mandatory_flag": True,
                "priority": "high",
                "confidence": 0.96,
                "normalized_text": "Support role-based access control",
            },
            {
                "source_reference": "Section 2.3",
                "category": "delivery",
                "text": "The bidder should provide implementation timeline assumptions.",
                "mandatory_flag": "shall" in text.lower(),
                "priority": "medium",
                "confidence": 0.84,
                "normalized_text": "Provide implementation timeline assumptions",
            },
        ]
        return ToolResult(status="success", data={"requirements": requirements}, confidence=0.9)

    def search_internal_docs(self, payload: dict) -> ToolResult:
        evidence = [
            EvidenceRef(
                source_title="Zero Trust Access Control Guide",
                source_type="solution_guide",
                source_reference="Page 4",
                snippet_text="Reference architecture includes centralized RBAC and audit logging.",
                relevance_score=0.94,
            ),
            EvidenceRef(
                source_title="Healthcare Proposal Template",
                source_type="past_proposal",
                source_reference="Section Security",
                snippet_text="Past winning proposal used phased delivery with assumptions and exclusions.",
                relevance_score=0.88,
            ),
        ]
        return ToolResult(
            status="success",
            data={"matches": [item.model_dump() for item in evidence]},
            evidence=evidence,
            confidence=0.87,
        )

    def generate_solution_options(self, payload: dict) -> ToolResult:
        options = [
            {
                "name": "Option A - Standard Platform",
                "summary": "Lower complexity option using standard components and limited customization.",
                "architecture_text": "Web portal, workflow service, retrieval layer, and audit store.",
                "assumptions": ["Customer permits standard deployment pattern."],
                "exclusions": ["No custom ERP integration in v1."],
                "strengths": ["Fast implementation", "Lower delivery risk"],
                "weaknesses": ["Less tailored workflow automation"],
                "risks": ["Possible change requests for niche compliance mappings"],
            },
            {
                "name": "Option B - Extended Enterprise",
                "summary": "Higher flexibility option with richer integration hooks and policy controls.",
                "architecture_text": "Adds integration gateway, approval workflows, and connector abstraction.",
                "assumptions": ["Internal data owners approve source integrations."],
                "exclusions": ["No autonomous submission workflow."],
                "strengths": ["Better enterprise fit", "Future-ready integrations"],
                "weaknesses": ["Higher complexity", "Longer rollout"],
                "risks": ["More dependency on source system readiness"],
            },
        ]
        return ToolResult(status="success", data={"options": options}, confidence=0.86)

    def build_compliance_matrix(self, payload: dict) -> ToolResult:
        items = [
            {
                "requirement_id": requirement_id,
                "compliance_status": "Comply",
                "response_text": "The proposed platform supports the requirement using approved internal architecture patterns.",
                "assumptions_text": "Subject to final source connector approval.",
                "evidence_json": '[{"source_title":"Zero Trust Access Control Guide","source_reference":"Page 4"}]',
            }
            for requirement_id in payload["requirement_ids"]
        ]
        return ToolResult(status="success", data={"items": items}, confidence=0.85)

    def generate_bom(self, payload: dict) -> ToolResult:
        items = [
            {
                "sku": "PS-AI-CORE",
                "description": "Presales AI Core Platform License",
                "quantity": 1,
                "uom": "lot",
                "category": "software",
                "optional_flag": False,
                "note": "Baseline platform capability",
            },
            {
                "sku": "PS-AI-INT",
                "description": "Integration Connector Pack",
                "quantity": 1,
                "uom": "lot",
                "category": "services",
                "optional_flag": True,
                "note": "Enable CRM and repository integrations",
            },
        ]
        return ToolResult(status="success", data={"items": items}, confidence=0.83)

    def draft_proposal_section(self, payload: dict) -> ToolResult:
        section_name = payload["section_name"]
        tone = payload.get("tone", "professional")
        content = (
            f"{section_name}: This draft is grounded in approved internal references and the extracted tender requirements. "
            f"It is written in a {tone} tone and clearly separates supported capabilities from assumptions."
        )
        return ToolResult(status="success", data={"content": content}, confidence=0.89)
