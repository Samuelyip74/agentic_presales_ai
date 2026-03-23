import json
import re
from collections import Counter
from dataclasses import dataclass
from math import sqrt
from io import BytesIO
from pathlib import Path

from docx import Document as DocxDocument
from openpyxl import load_workbook
from pypdf import PdfReader
from pptx import Presentation
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ComplianceItem, Document, ProposalArtifact, Requirement, SolutionOption, Workspace
from app.schemas.common import EvidenceRef, ToolResult


STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "with",
    "will",
    "shall",
    "should",
}


@dataclass
class SearchCandidate:
    source_title: str
    source_type: str
    source_reference: str
    snippet_text: str
    relevance_score: float


def tokenize(text: str) -> list[str]:
    return [token for token in re.findall(r"[a-zA-Z0-9]{3,}", text.lower()) if token not in STOP_WORDS]


def cosine_similarity(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    common = set(a) & set(b)
    numerator = sum(a[token] * b[token] for token in common)
    denominator = sqrt(sum(value * value for value in a.values())) * sqrt(sum(value * value for value in b.values()))
    return numerator / denominator if denominator else 0.0


def split_sentences(text: str) -> list[str]:
    blocks = [part.strip() for part in re.split(r"[\r\n]+", text) if part.strip()]
    sentences: list[str] = []
    for block in blocks:
        if len(block) < 20:
            continue
        sentences.extend(
            part.strip(" -\t")
            for part in re.split(r"(?<=[.!?])\s+", block)
            if len(part.strip(" -\t")) >= 25
        )
    return sentences


def detect_category(text: str) -> str:
    lowered = text.lower()
    if any(term in lowered for term in ["security", "rbac", "identity", "audit", "access control", "encrypt"]):
        return "security"
    if any(term in lowered for term in ["uptime", "latency", "performance", "availability", "scalable"]):
        return "non-functional"
    if any(term in lowered for term in ["support", "maintenance", "warranty", "sla"]):
        return "support"
    if any(term in lowered for term in ["train", "workshop", "knowledge transfer"]):
        return "training"
    if any(term in lowered for term in ["delivery", "timeline", "milestone", "implementation", "rollout"]):
        return "delivery"
    if any(term in lowered for term in ["comply", "compliance", "regulation", "iso", "policy"]):
        return "compliance"
    if any(term in lowered for term in ["integrate", "api", "architecture", "platform", "solution", "system"]):
        return "technical"
    return "functional"


def infer_priority(text: str) -> str:
    lowered = text.lower()
    if any(term in lowered for term in ["must", "shall", "mandatory", "critical"]):
        return "high"
    if any(term in lowered for term in ["should", "important", "target"]):
        return "medium"
    return "low"


def build_reference(index: int, text: str) -> str:
    match = re.match(r"(?P<section>\d+(\.\d+)*)", text)
    if match:
        return f"Section {match.group('section')}"
    return f"Paragraph {index + 1}"


class RealToolRegistry:
    def __init__(self, db: Session):
        self.db = db

    def provider_name(self) -> str:
        return "local"

    def parse_document(self, payload: dict) -> ToolResult:
        text = payload.get("parsed_text") or ""
        raw_bytes = payload.get("raw_bytes") or b""
        filename = payload["filename"]

        if raw_bytes and not text:
            text = self._extract_text_from_bytes(filename=filename, raw_bytes=raw_bytes)

        cleaned = re.sub(r"[ \t]+", " ", text).strip()
        if not cleaned:
            cleaned = f"{filename} uploaded, but automatic text extraction could not recover usable text. User review required."
            return ToolResult(
                status="partial",
                data={"parsed_text": cleaned},
                warnings=["Automatic extraction is limited for this file type. Paste source text manually for better results."],
                confidence=0.45,
            )

        line_count = len([line for line in cleaned.splitlines() if line.strip()]) or 1
        return ToolResult(
            status="success",
            data={"parsed_text": cleaned, "line_count": line_count},
            confidence=0.88,
        )

    def _extract_text_from_bytes(self, *, filename: str, raw_bytes: bytes) -> str:
        suffix = Path(filename).suffix.lower()
        if suffix in {".txt", ".md", ".csv", ".json", ".log"}:
            for encoding in ("utf-8", "utf-16", "latin-1"):
                try:
                    return raw_bytes.decode(encoding)
                except UnicodeDecodeError:
                    continue
            return ""

        if suffix == ".pdf":
            return self._extract_pdf_text(raw_bytes)

        if suffix == ".docx":
            return self._extract_docx_text(raw_bytes)

        if suffix == ".xlsx":
            return self._extract_xlsx_text(raw_bytes)

        if suffix == ".pptx":
            return self._extract_pptx_text(raw_bytes)

        return ""

    def _extract_pdf_text(self, raw_bytes: bytes) -> str:
        reader = PdfReader(BytesIO(raw_bytes))
        pages: list[str] = []
        for index, page in enumerate(reader.pages):
            page_text = (page.extract_text() or "").strip()
            if page_text:
                pages.append(f"[Page {index + 1}]\n{page_text}")
        return "\n\n".join(pages)

    def _extract_docx_text(self, raw_bytes: bytes) -> str:
        document = DocxDocument(BytesIO(raw_bytes))
        parts: list[str] = []

        paragraphs = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
        parts.extend(paragraphs)

        for table_index, table in enumerate(document.tables, start=1):
            rows: list[str] = []
            for row in table.rows:
                values = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if values:
                    rows.append(" | ".join(values))
            if rows:
                parts.append(f"[Table {table_index}]")
                parts.extend(rows)

        return "\n".join(parts)

    def _extract_xlsx_text(self, raw_bytes: bytes) -> str:
        workbook = load_workbook(filename=BytesIO(raw_bytes), data_only=True)
        parts: list[str] = []

        for worksheet in workbook.worksheets:
            sheet_rows: list[str] = []
            for row in worksheet.iter_rows(values_only=True):
                values = [str(value).strip() for value in row if value is not None and str(value).strip()]
                if values:
                    sheet_rows.append(" | ".join(values))
            if sheet_rows:
                parts.append(f"[Sheet: {worksheet.title}]")
                parts.extend(sheet_rows)

        return "\n".join(parts)

    def _extract_pptx_text(self, raw_bytes: bytes) -> str:
        presentation = Presentation(BytesIO(raw_bytes))
        slides: list[str] = []

        for slide_index, slide in enumerate(presentation.slides, start=1):
            texts: list[str] = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text:
                    text = shape.text.strip()
                    if text:
                        texts.append(text)
            if texts:
                slides.append(f"[Slide {slide_index}]\n" + "\n".join(texts))

        return "\n\n".join(slides)

    def extract_requirements(self, payload: dict) -> ToolResult:
        text = payload.get("text", "")
        candidates = split_sentences(text)
        requirements = []
        for index, sentence in enumerate(candidates):
            lowered = sentence.lower()
            if not any(term in lowered for term in ["shall", "must", "should", "required", "support", "provide", "comply"]):
                continue
            requirements.append(
                {
                    "source_reference": build_reference(index, sentence),
                    "category": detect_category(sentence),
                    "text": sentence,
                    "mandatory_flag": any(term in lowered for term in ["shall", "must", "mandatory", "required"]),
                    "priority": infer_priority(sentence),
                    "confidence": 0.82 if "shall" in lowered or "must" in lowered else 0.71,
                    "normalized_text": re.sub(r"\s+", " ", sentence).strip(),
                }
            )

        if not requirements and text.strip():
            fallback = text.strip().splitlines()[0][:280]
            requirements.append(
                {
                    "source_reference": "Paragraph 1",
                    "category": detect_category(fallback),
                    "text": fallback,
                    "mandatory_flag": False,
                    "priority": "medium",
                    "confidence": 0.42,
                    "normalized_text": fallback,
                }
            )

        return ToolResult(status="success", data={"requirements": requirements}, confidence=0.79 if requirements else 0.3)

    def _search_candidates(self, workspace_id: str, query: str) -> list[SearchCandidate]:
        query_counter = Counter(tokenize(query))
        candidates: list[SearchCandidate] = []

        documents = self.db.scalars(select(Document).where(Document.workspace_id == workspace_id)).all()
        for document in documents:
            source_text = document.parsed_text or ""
            for index, chunk in enumerate(split_sentences(source_text) or [source_text]):
                snippet = chunk.strip()
                if len(snippet) < 20:
                    continue
                score = cosine_similarity(query_counter, Counter(tokenize(snippet)))
                if score <= 0:
                    continue
                candidates.append(
                    SearchCandidate(
                        source_title=document.filename,
                        source_type=document.document_type,
                        source_reference=f"Chunk {index + 1}",
                        snippet_text=snippet[:500],
                        relevance_score=score,
                    )
                )

        artifacts = self.db.scalars(select(ProposalArtifact).where(ProposalArtifact.workspace_id == workspace_id)).all()
        for artifact in artifacts:
            snippet = artifact.content or ""
            score = cosine_similarity(query_counter, Counter(tokenize(snippet)))
            if score <= 0:
                continue
            candidates.append(
                SearchCandidate(
                    source_title=artifact.title,
                    source_type=artifact.artifact_type,
                    source_reference=f"Version {artifact.version}",
                    snippet_text=snippet[:500],
                    relevance_score=score,
                )
            )

        candidates.sort(key=lambda item: item.relevance_score, reverse=True)
        return candidates[:5]

    def search_internal_docs(self, payload: dict) -> ToolResult:
        workspace_id = payload["workspace_id"]
        query = payload["query"]
        candidates = self._search_candidates(workspace_id, query)
        evidence = [
            EvidenceRef(
                source_title=item.source_title,
                source_type=item.source_type,
                source_reference=item.source_reference,
                snippet_text=item.snippet_text,
                relevance_score=round(item.relevance_score, 4),
            )
            for item in candidates
        ]
        return ToolResult(
            status="success" if evidence else "partial",
            data={"matches": [item.model_dump() for item in evidence]},
            evidence=evidence,
            warnings=[] if evidence else ["No strong internal evidence found for the query."],
            confidence=round(evidence[0].relevance_score, 2) if evidence else 0.2,
        )

    def generate_solution_options(self, payload: dict) -> ToolResult:
        workspace = self.db.get(Workspace, payload["workspace_id"])
        requirements = self.db.scalars(select(Requirement).where(Requirement.workspace_id == payload["workspace_id"])).all()
        category_counts = Counter(req.category for req in requirements)
        mandatory_count = sum(1 for req in requirements if req.mandatory_flag)
        security_heavy = category_counts.get("security", 0) > 0
        delivery_heavy = category_counts.get("delivery", 0) > 0

        base_arch = ["web workspace", "agent orchestration service", "audit logging", "workspace metadata store"]
        if security_heavy:
            base_arch.append("access control and traceability controls")
        if delivery_heavy:
            base_arch.append("delivery planning workflow")

        options = [
            {
                "name": "Option A - Guided Standard Delivery",
                "summary": f"Balanced delivery path for {mandatory_count or 'current'} core requirements with lower implementation complexity.",
                "architecture_text": "Architecture includes " + ", ".join(base_arch) + ". It emphasizes standard workflows and faster deployment.",
                "assumptions": [
                    "Customer accepts standard operating model for approvals and reviews.",
                    "Internal repositories contain enough approved content for first-pass drafting.",
                ],
                "exclusions": [
                    "Custom external marketplace integrations are deferred from v1.",
                ],
                "strengths": [
                    "Lower delivery risk",
                    "Faster path to first usable proposal outputs",
                ],
                "weaknesses": [
                    "Less customizable for niche workflows",
                ],
                "risks": [
                    "May require later workflow tailoring if tender governance is highly bespoke",
                ],
            },
            {
                "name": "Option B - Governed Enterprise Workbench",
                "summary": f"Higher-control option tailored for teams with stronger governance, compliance, and review demands across {len(requirements)} extracted requirements.",
                "architecture_text": "Architecture adds evidence retrieval orchestration, approval checkpoints, richer compliance handling, and reusable proposal content pipelines.",
                "assumptions": [
                    "Stakeholders will maintain approved internal knowledge sources.",
                    "Security and compliance reviewers participate in the review cycle.",
                ],
                "exclusions": [
                    "No autonomous bid submission or unapproved CRM write-back.",
                ],
                "strengths": [
                    "Better traceability and governance",
                    "Improved compliance and proposal reuse",
                ],
                "weaknesses": [
                    "Longer setup and knowledge curation effort",
                ],
                "risks": [
                    "Adoption can slow if source quality and ownership are weak",
                ],
            },
        ]

        if workspace and workspace.industry:
            for option in options:
                option["summary"] += f" The option is framed for {workspace.industry.lower()} opportunities."

        return ToolResult(status="success", data={"options": options}, confidence=0.81)

    def build_compliance_matrix(self, payload: dict) -> ToolResult:
        items = []
        for requirement_id in payload["requirement_ids"]:
            requirement = self.db.get(Requirement, requirement_id)
            if not requirement:
                continue

            evidence_result = self.search_internal_docs(
                {"workspace_id": payload["workspace_id"], "query": requirement.text}
            )
            evidence = evidence_result.evidence
            top_score = evidence[0].relevance_score if evidence else 0.0

            if top_score >= 0.18:
                status = "Comply"
            elif requirement.mandatory_flag:
                status = "Clarification Needed"
            else:
                status = "Partially Comply"

            evidence_json = json.dumps([item.model_dump() for item in evidence[:3]])
            response_text = (
                "The requirement is addressed through the proposed presales workbench capabilities and linked internal references."
                if evidence
                else "No strong internal evidence was found, so the requirement needs clarification or a scoped assumption."
            )
            assumptions_text = (
                "Final response remains subject to review of source material freshness."
                if evidence
                else "Assumption: delivery team will confirm fit or define a gap response."
            )
            items.append(
                {
                    "requirement_id": requirement_id,
                    "compliance_status": status,
                    "response_text": response_text,
                    "assumptions_text": assumptions_text,
                    "evidence_json": evidence_json,
                }
            )

        return ToolResult(status="success", data={"items": items}, confidence=0.78 if items else 0.35)

    def generate_bom(self, payload: dict) -> ToolResult:
        solution = self.db.get(SolutionOption, payload["solution_option_id"])
        requirements = self.db.scalars(select(Requirement).where(Requirement.workspace_id == payload["workspace_id"])).all()
        category_counts = Counter(req.category for req in requirements)

        items = [
            {
                "sku": "PS-AI-WS",
                "description": "Presales Agentic Workspace Core",
                "quantity": 1,
                "uom": "lot",
                "category": "software",
                "optional_flag": False,
                "note": "Core workspace, orchestration, and audit capabilities",
            },
            {
                "sku": "PS-AI-KB",
                "description": "Internal Knowledge Retrieval Module",
                "quantity": 1,
                "uom": "lot",
                "category": "software",
                "optional_flag": False,
                "note": "Supports evidence-backed retrieval over approved documents",
            },
        ]

        if category_counts.get("security", 0) or (solution and "Governed" in solution.name):
            items.append(
                {
                    "sku": "PS-AI-GOV",
                    "description": "Governance and Traceability Pack",
                    "quantity": 1,
                    "uom": "lot",
                    "category": "software",
                    "optional_flag": False,
                    "note": "Adds stronger compliance and audit workflow support",
                }
            )

        if category_counts.get("training", 0):
            items.append(
                {
                    "sku": "PS-AI-TRN",
                    "description": "Enablement and Training Service",
                    "quantity": 1,
                    "uom": "service",
                    "category": "services",
                    "optional_flag": True,
                    "note": "Recommended when formal training requirements exist",
                }
            )

        items.append(
            {
                "sku": "PS-AI-IMP",
                "description": "Implementation and Configuration Services",
                "quantity": max(1, len(requirements) // 8 or 1),
                "uom": "week",
                "category": "services",
                "optional_flag": False,
                "note": "Indicative professional services estimate based on extracted complexity",
            }
        )

        return ToolResult(status="success", data={"items": items}, confidence=0.8)

    def draft_proposal_section(self, payload: dict) -> ToolResult:
        workspace = self.db.get(Workspace, payload["workspace_id"])
        requirements = self.db.scalars(select(Requirement).where(Requirement.workspace_id == payload["workspace_id"])).all()
        solutions = self.db.scalars(select(SolutionOption).where(SolutionOption.workspace_id == payload["workspace_id"])).all()
        compliance_items = self.db.scalars(select(ComplianceItem).where(ComplianceItem.workspace_id == payload["workspace_id"])).all()

        supported_topics = Counter(req.category for req in requirements)
        leading_solution = solutions[0].name if solutions else "the preferred solution option"
        section_name = payload["section_name"]
        tone = payload.get("tone", "professional")

        lines = [
            f"{section_name}",
            "",
            f"This {tone} draft is prepared for {workspace.customer_name if workspace else 'the customer'} and is grounded in the currently indexed workspace evidence.",
            f"The current workspace contains {len(requirements)} extracted requirements spanning {', '.join(sorted(supported_topics)) or 'pending categorization'}.",
            f"Our recommended starting point is {leading_solution}, which balances proposal acceleration, evidence traceability, and human review controls.",
            "The platform approach emphasizes workspace governance, requirement extraction, evidence-backed compliance drafting, BOM preparation, and proposal section generation.",
            "Assumptions remain explicitly labeled where the available source material does not yet provide definitive confirmation.",
            f"Current compliance analysis has reviewed {len(compliance_items)} requirement records and should be refined further during presales review.",
        ]

        return ToolResult(status="success", data={"content": "\n".join(lines)}, confidence=0.82)
