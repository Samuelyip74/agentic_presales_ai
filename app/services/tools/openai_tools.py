import json
from typing import Literal

from openai import OpenAI
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import ComplianceItem, Requirement, SolutionOption, Workspace
from app.schemas.common import ToolResult
from app.services.tools.real_tools import RealToolRegistry, build_reference, detect_category, infer_priority


class RequirementCandidate(BaseModel):
    source_reference: str | None = None
    category: str
    text: str
    mandatory_flag: bool
    priority: str | None = None
    confidence: float
    normalized_text: str | None = None


class RequirementEnvelope(BaseModel):
    requirements: list[RequirementCandidate] = Field(default_factory=list)


class SolutionCandidate(BaseModel):
    name: str
    summary: str
    architecture_text: str
    assumptions: list[str] = Field(default_factory=list)
    exclusions: list[str] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)


class SolutionEnvelope(BaseModel):
    options: list[SolutionCandidate] = Field(default_factory=list)


class ComplianceDraftCandidate(BaseModel):
    requirement_id: str
    compliance_status: Literal["Comply", "Partially Comply", "Does Not Comply", "Clarification Needed"]
    response_text: str
    assumptions_text: str | None = None


class ComplianceEnvelope(BaseModel):
    items: list[ComplianceDraftCandidate] = Field(default_factory=list)


class ProposalEnvelope(BaseModel):
    content: str


class OpenAIToolRegistry(RealToolRegistry):
    def __init__(self, db: Session | None, settings: Settings | None = None):
        super().__init__(db)
        self.settings = settings or get_settings()
        self.client = OpenAI(api_key=self.settings.openai_api_key)

    def provider_name(self) -> str:
        return "openai"

    def extract_requirements(self, payload: dict) -> ToolResult:
        text = (payload.get("text") or "").strip()
        if not text:
            return super().extract_requirements(payload)
        context = payload.get("context") or {}
        document = payload.get("document") or {}

        try:
            data = self._json_completion(
                developer_prompt=(
                    "You extract presales requirements from tender and bid documents. "
                    "Return only grounded requirements from the provided text and context. "
                    "Do not invent page numbers, products, or capabilities. "
                    "Use categories from: functional, technical, non-functional, security, compliance, delivery, support, training. "
                    "Mark mandatory_flag true only when the text clearly implies mandatory language. "
                    "Preserve the customer's original wording in the text field wherever possible. "
                    "Use normalized_text only for a concise cleaned variant. "
                    "Include source_reference when it can be inferred from headings or line structure. "
                    "Do not collapse multiple distinct requirements into one unless the source sentence is genuinely single-requirement."
                ),
                user_prompt=(
                    "Extract the most important requirements from this source text. "
                    "For each item, return source_reference, category, text, normalized_text, mandatory_flag, priority, and confidence.\n\n"
                    f"Workspace context:\n{json.dumps(context, ensure_ascii=True)}\n\n"
                    f"Selected document:\n{json.dumps(document, ensure_ascii=True)}\n\n"
                    f"Source text:\n{text[:18000]}"
                ),
            )
            requirements = self._normalize_requirements(data)
            if not requirements:
                raise ValueError("OpenAI returned no requirements")
            return ToolResult(status="success", data={"requirements": requirements}, confidence=0.89)
        except Exception as exc:
            fallback = super().extract_requirements(payload)
            fallback.warnings.append(f"OpenAI extraction fallback used: {exc}")
            return fallback

    def generate_solution_options(self, payload: dict) -> ToolResult:
        if not self.db:
            return super().generate_solution_options(payload)

        requirement_rows = self._get_requirements(payload["workspace_id"], payload.get("requirement_ids"))
        if not requirement_rows:
            return super().generate_solution_options(payload)

        workspace = self.db.get(Workspace, payload["workspace_id"])
        context = payload.get("context") or {}
        requirement_summary = [
            {
                "id": item.id,
                "category": item.category,
                "text": item.text,
                "mandatory_flag": item.mandatory_flag,
                "priority": item.priority,
            }
            for item in requirement_rows[:30]
        ]

        try:
            data = self._json_completion(
                developer_prompt=(
                    "You are a presales solution architect. "
                    "Generate two distinct, realistic solution options grounded only in the provided workspace context and requirements. "
                    "Do not invent unsupported external integrations or commitments. "
                    "State assumptions and exclusions explicitly. "
                    "Make the two options meaningfully different in governance, complexity, or delivery approach. "
                    "Return JSON with an options array. Each option must include name, summary, architecture_text, assumptions, exclusions, strengths, weaknesses, and risks."
                ),
                user_prompt=(
                    "Generate two solution options for this workspace.\n"
                    f"Workspace: {json.dumps(self._workspace_context(workspace), ensure_ascii=True)}\n"
                    f"Workspace context bundle: {json.dumps(context, ensure_ascii=True)}\n"
                    f"Constraints: {json.dumps(payload.get('constraints') or [], ensure_ascii=True)}\n"
                    f"Requirements: {json.dumps(requirement_summary, ensure_ascii=True)}"
                ),
            )
            options = self._normalize_solution_options(data)
            if not options:
                raise ValueError("OpenAI returned no solution options")
            return ToolResult(status="success", data={"options": options[:2]}, confidence=0.87)
        except Exception as exc:
            fallback = super().generate_solution_options(payload)
            fallback.warnings.append(f"OpenAI solution fallback used: {exc}")
            return fallback

    def build_compliance_matrix(self, payload: dict) -> ToolResult:
        if not self.db:
            return super().build_compliance_matrix(payload)

        requirement_rows = [self.db.get(Requirement, requirement_id) for requirement_id in payload["requirement_ids"]]
        requirement_rows = [item for item in requirement_rows if item]
        if not requirement_rows:
            return super().build_compliance_matrix(payload)

        evidence_map: dict[str, list[dict]] = {}
        prompt_items: list[dict] = []
        context = payload.get("context") or {}
        for requirement in requirement_rows:
            evidence_result = self.search_internal_docs(
                {"workspace_id": payload["workspace_id"], "query": requirement.text}
            )
            evidence = [item.model_dump() for item in evidence_result.evidence[:3]]
            evidence_map[requirement.id] = evidence
            prompt_items.append(
                {
                    "requirement_id": requirement.id,
                    "text": requirement.text,
                    "mandatory_flag": requirement.mandatory_flag,
                    "priority": requirement.priority,
                    "category": requirement.category,
                    "evidence": evidence,
                }
            )

        try:
            data = self._json_completion(
                developer_prompt=(
                    "You draft presales compliance rows. "
                    "Classify each requirement using only the supplied evidence. "
                    "If evidence is weak for a mandatory requirement, prefer Clarification Needed. "
                    "Keep response_text concise and professional. "
                    "Do not claim full compliance when evidence is weak or indirect. "
                    "Use assumptions_text only when a clearly labeled assumption is needed. "
                    "For each item, return requirement_id, compliance_status, response_text, and assumptions_text."
                ),
                user_prompt=(
                    "Build compliance draft items for these requirements. "
                    "Use only the provided evidence snippets.\n"
                    f"Workspace context: {json.dumps(context, ensure_ascii=True)}\n"
                    f"Requirement set: {json.dumps(prompt_items, ensure_ascii=True)}"
                ),
            )
            normalized_items = self._normalize_compliance_items(data)
            items: list[dict] = []
            for item in normalized_items:
                items.append(
                    {
                        "requirement_id": item["requirement_id"],
                        "compliance_status": item["compliance_status"],
                        "response_text": item["response_text"],
                        "assumptions_text": item["assumptions_text"],
                        "evidence_json": json.dumps(evidence_map.get(item["requirement_id"], [])),
                    }
                )
            if not items:
                raise ValueError("OpenAI returned no compliance items")
            return ToolResult(status="success", data={"items": items}, confidence=0.86)
        except Exception as exc:
            fallback = super().build_compliance_matrix(payload)
            fallback.warnings.append(f"OpenAI compliance fallback used: {exc}")
            return fallback

    def draft_proposal_section(self, payload: dict) -> ToolResult:
        if not self.db:
            return super().draft_proposal_section(payload)

        workspace = self.db.get(Workspace, payload["workspace_id"])
        requirements = self.db.scalars(
            select(Requirement).where(Requirement.workspace_id == payload["workspace_id"])
        ).all()
        solutions = self.db.scalars(
            select(SolutionOption).where(SolutionOption.workspace_id == payload["workspace_id"])
        ).all()
        compliance_items = self.db.scalars(
            select(ComplianceItem).where(ComplianceItem.workspace_id == payload["workspace_id"])
        ).all()

        context = {
            "workspace": self._workspace_context(workspace),
            "section_name": payload["section_name"],
            "tone": payload.get("tone", "professional"),
            "inputs": payload.get("inputs") or {},
            "workspace_context_bundle": payload.get("context") or {},
            "requirements": [
                {
                    "category": item.category,
                    "text": item.text,
                    "mandatory_flag": item.mandatory_flag,
                }
                for item in requirements[:20]
            ],
            "solutions": [
                {
                    "name": item.name,
                    "summary": item.summary,
                    "architecture_text": item.architecture_text,
                }
                for item in solutions[:3]
            ],
            "compliance_summary": [
                {
                    "requirement_id": item.requirement_id,
                    "status": item.compliance_status,
                }
                for item in compliance_items[:20]
            ],
        }

        try:
            data = self._json_completion(
                developer_prompt=(
                    "You draft presales proposal sections. "
                    "Use professional business language. "
                    "Do not claim guaranteed compliance or delivery unless the provided context supports it. "
                    "Explicitly signal assumptions where needed. "
                    "Ground the section in the provided requirements, solution options, and compliance context. "
                    "Return a JSON object with a content field containing the full section text."
                ),
                user_prompt=(
                    "Draft the requested proposal section using this workspace context.\n"
                    f"{json.dumps(context, ensure_ascii=True)}"
                ),
            )
            content = self._normalize_proposal_content(data)
            if not content:
                raise ValueError("OpenAI returned no proposal content")
            return ToolResult(status="success", data={"content": content}, confidence=0.88)
        except Exception as exc:
            fallback = super().draft_proposal_section(payload)
            fallback.warnings.append(f"OpenAI proposal fallback used: {exc}")
            return fallback

    def _json_completion(self, *, developer_prompt: str, user_prompt: str) -> dict:
        response = self.client.responses.create(
            model=self.settings.openai_model,
            reasoning={"effort": self.settings.openai_reasoning_effort},
            input=[
                {"role": "developer", "content": f"{developer_prompt} Return valid JSON only."},
                {"role": "user", "content": f"{user_prompt}\n\nRespond in JSON only."},
            ],
            text={"format": {"type": "json_object"}},
        )
        output = (response.output_text or "").strip()
        if not output:
            raise ValueError("Empty response from OpenAI")
        return json.loads(output)

    def _normalize_requirements(self, data: dict) -> list[dict]:
        items = data.get("requirements") or []
        normalized: list[dict] = []
        for index, item in enumerate(items):
            if isinstance(item, RequirementCandidate):
                candidate = item.model_dump()
                if candidate.get("text", "").strip():
                    normalized.append(candidate)
                continue

            if not isinstance(item, dict):
                continue

            text = (
                item.get("text")
                or item.get("statement")
                or item.get("requirement_text")
                or item.get("requirement")
                or item.get("normalized_text")
                or ""
            ).strip()
            if not text:
                continue

            category = item.get("category") or detect_category(text)
            mandatory_flag = bool(
                item.get("mandatory_flag")
                if item.get("mandatory_flag") is not None
                else any(term in text.lower() for term in ["shall", "must", "mandatory", "required"])
            )
            priority = item.get("priority") or infer_priority(text)
            confidence = self._normalize_confidence(item.get("confidence", 0.85))
            source_reference = item.get("source_reference") or item.get("reference") or build_reference(index, text)
            normalized_text = item.get("normalized_text") or text

            normalized.append(
                {
                    "source_reference": source_reference,
                    "category": category,
                    "text": text,
                    "mandatory_flag": mandatory_flag,
                    "priority": priority,
                    "confidence": confidence,
                    "normalized_text": normalized_text,
                }
            )
        return normalized

    def _normalize_solution_options(self, data: dict) -> list[dict]:
        items = (
            data.get("options")
            or data.get("solution_options")
            or data.get("approach_options")
            or data.get("alternatives")
            or []
        )
        if not items and isinstance(data.get("recommended_option"), dict):
            items = [data["recommended_option"]]
            if isinstance(data.get("alternative_option"), dict):
                items.append(data["alternative_option"])
        if not items:
            items = [
                value
                for key, value in data.items()
                if isinstance(value, dict) and any(token in key.lower() for token in ["option", "approach", "alternative"])
            ]
        normalized: list[dict] = []
        for index, item in enumerate(items):
            if isinstance(item, SolutionCandidate):
                normalized.append(item.model_dump())
                continue

            if not isinstance(item, dict):
                continue

            name = (
                item.get("name")
                or item.get("option_name")
                or item.get("title")
                or f"Option {index + 1}"
            )
            summary = (
                item.get("summary")
                or item.get("description")
                or item.get("overview")
                or item.get("executive_summary")
                or ""
            )
            architecture_text = (
                item.get("architecture_text")
                or item.get("architecture")
                or item.get("architecture_description")
                or item.get("solution_architecture")
                or item.get("design")
                or ""
            )
            name = self._normalize_text_value(name)
            summary = self._normalize_text_value(summary)
            architecture_text = self._normalize_text_value(architecture_text)
            assumptions = self._normalize_string_list(item.get("assumptions"))
            exclusions = self._normalize_string_list(item.get("exclusions"))
            strengths = self._normalize_string_list(item.get("strengths") or item.get("pros"))
            weaknesses = self._normalize_string_list(item.get("weaknesses") or item.get("cons"))
            risks = self._normalize_string_list(item.get("risks"))

            if not summary and architecture_text:
                summary = architecture_text
            if not architecture_text and summary:
                architecture_text = summary
            if not name or not summary or not architecture_text:
                continue

            normalized.append(
                {
                    "name": name,
                    "summary": summary,
                    "architecture_text": architecture_text,
                    "assumptions": assumptions,
                    "exclusions": exclusions,
                    "strengths": strengths,
                    "weaknesses": weaknesses,
                    "risks": risks,
                }
            )
        return normalized

    def _normalize_compliance_items(self, data: dict) -> list[dict]:
        items = data.get("items") or data.get("compliance_items") or []
        normalized: list[dict] = []
        for item in items:
            if isinstance(item, ComplianceDraftCandidate):
                normalized.append(item.model_dump())
                continue

            if not isinstance(item, dict):
                continue

            requirement_id = str(item.get("requirement_id") or item.get("id") or "").strip()
            if not requirement_id:
                continue

            raw_status = (
                item.get("compliance_status")
                or item.get("status")
                or item.get("classification")
                or item.get("assessment")
                or ""
            )
            compliance_status = self._normalize_compliance_status(str(raw_status))
            response_text = (
                item.get("response_text")
                or item.get("response")
                or item.get("proposed_response")
                or item.get("rationale")
                or ""
            ).strip()
            assumptions_text = (
                item.get("assumptions_text")
                or item.get("assumption")
                or item.get("assumptions")
                or item.get("notes")
                or None
            )

            if not compliance_status:
                continue
            if not response_text:
                response_text = "Assessment generated from supplied evidence and pending reviewer confirmation."

            normalized.append(
                {
                    "requirement_id": requirement_id,
                    "compliance_status": compliance_status,
                    "response_text": response_text,
                    "assumptions_text": assumptions_text,
                }
            )
        return normalized

    def _normalize_compliance_status(self, value: str) -> str | None:
        compact = value.strip().lower().replace("-", " ")
        if not compact:
            return None
        if "clarification" in compact or "clarify" in compact:
            return "Clarification Needed"
        if "does not comply" in compact or "non compliant" in compact or "noncompliant" in compact:
            return "Does Not Comply"
        if "partial" in compact:
            return "Partially Comply"
        if "comply" in compact or "compliant" in compact or "supported" in compact:
            return "Comply"
        return None

    def _normalize_proposal_content(self, data: dict) -> str:
        if not isinstance(data, dict):
            return ""

        direct_content = data.get("content") or data.get("section_text") or data.get("text") or data.get("body")
        if isinstance(direct_content, str) and direct_content.strip():
            return direct_content.strip()

        section_name = str(data.get("section_name") or "Proposal Section").strip()
        summary = data.get("summary")
        overview = data.get("overview")
        recommendations = data.get("recommendations")
        assumptions = data.get("assumptions")
        bullets = data.get("bullets") or data.get("key_points") or data.get("points")

        parts: list[str] = [section_name]

        for value in (summary, overview):
            if isinstance(value, str) and value.strip():
                parts.append("")
                parts.append(value.strip())

        if isinstance(bullets, list) and bullets:
            parts.append("")
            for item in bullets:
                if isinstance(item, str) and item.strip():
                    parts.append(f"- {item.strip()}")

        if isinstance(recommendations, list) and recommendations:
            parts.append("")
            parts.append("Recommendations:")
            for item in recommendations:
                if isinstance(item, str) and item.strip():
                    parts.append(f"- {item.strip()}")

        if isinstance(assumptions, list) and assumptions:
            parts.append("")
            parts.append("Assumptions:")
            for item in assumptions:
                if isinstance(item, str) and item.strip():
                    parts.append(f"- {item.strip()}")

        rendered = "\n".join(parts).strip()
        if rendered == section_name:
            return ""
        return rendered

    def _normalize_confidence(self, value) -> float:
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            compact = value.strip().lower()
            if compact in {"high", "strong"}:
                return 0.9
            if compact in {"medium", "moderate"}:
                return 0.7
            if compact in {"low", "weak"}:
                return 0.4
            try:
                return float(compact)
            except ValueError:
                return 0.85
        return 0.85

    def _normalize_string_list(self, value) -> list[str]:
        if isinstance(value, list):
            normalized: list[str] = []
            for item in value:
                text = self._normalize_text_value(item)
                if text:
                    normalized.append(text)
            return normalized
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        return []

    def _normalize_text_value(self, value) -> str:
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, dict):
            for key in (
                "text",
                "content",
                "summary",
                "description",
                "overview",
                "body",
                "value",
                "details",
            ):
                nested = value.get(key)
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
                if isinstance(nested, list):
                    parts = [self._normalize_text_value(item) for item in nested]
                    rendered = " ".join(part for part in parts if part)
                    if rendered.strip():
                        return rendered.strip()
            if value:
                flattened = " ".join(
                    self._normalize_text_value(item)
                    for item in value.values()
                ).strip()
                return flattened
            return ""
        if isinstance(value, list):
            rendered = " ".join(self._normalize_text_value(item) for item in value).strip()
            return rendered
        if value is None:
            return ""
        return str(value).strip()

    def _get_requirements(self, workspace_id: str, requirement_ids: list[str] | None) -> list[Requirement]:
        if not self.db:
            return []
        if requirement_ids:
            return [item for item in (self.db.get(Requirement, requirement_id) for requirement_id in requirement_ids) if item]
        return self.db.scalars(select(Requirement).where(Requirement.workspace_id == workspace_id)).all()

    def _workspace_context(self, workspace: Workspace | None) -> dict:
        if not workspace:
            return {}
        return {
            "opportunity_id": workspace.opportunity_id,
            "name": workspace.name,
            "customer_name": workspace.customer_name,
            "industry": workspace.industry,
            "region": workspace.region,
            "due_date": workspace.due_date,
            "status": workspace.status,
        }
