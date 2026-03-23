import os
from io import BytesIO

from fastapi.testclient import TestClient
from docx import Document
from openpyxl import Workbook
from pptx import Presentation

os.environ["PRESALES_OPENAI_ENABLED"] = "false"

from app.main import app
from app.core.config import get_settings
from app.services.tools import build_tool_registry
from app.services.tools.openai_tools import OpenAIToolRegistry
from app.services.tools.real_tools import RealToolRegistry


client = TestClient(app)


def test_health_and_root() -> None:
    root = client.get("/")
    assert root.status_code == 200
    assert "text/html" in root.headers["content-type"]
    assert "Opportunity Workbench" in root.text

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    provider = client.get("/api/provider")
    assert provider.status_code == 200
    assert provider.json()["provider"] in {"local", "openai"}


def test_agent_end_to_end_flow() -> None:
    workspace = client.post(
        "/api/workspaces",
        json={
            "opportunity_id": "OPP-002",
            "name": "Public Sector Tender",
            "customer_name": "Gov Agency",
        },
    ).json()

    response = client.post(
        "/api/agent/run",
        json={
            "workspace_id": workspace["id"],
            "instruction": "Extract requirements, generate two solution options, build a compliance matrix, generate a BOM, and draft a proposal section.",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["provider"] in {"local", "openai"}
    assert "requirements" in body["outputs"]
    assert "solutions" in body["outputs"]
    assert "compliance" in body["outputs"]
    assert "bom" in body["outputs"]
    assert "proposal_artifact" in body["outputs"]


def test_agent_planner_infers_package_workflow() -> None:
    workspace = client.post(
        "/api/workspaces",
        json={
            "opportunity_id": "OPP-PLAN",
            "name": "Healthcare Bid",
            "customer_name": "Health Co",
        },
    ).json()

    client.post(
        "/api/documents",
        json={
            "workspace_id": workspace["id"],
            "filename": "rfp.txt",
            "document_type": "RFP",
            "parsed_text": "The platform shall support audit logging. The bidder should provide an implementation timeline.",
        },
    )

    response = client.post(
        "/api/agent/run",
        json={
            "workspace_id": workspace["id"],
            "instruction": "Prepare a bid package for this opportunity.",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert "requirements" in body["outputs"]
    assert "solutions" in body["outputs"]
    assert "compliance" in body["outputs"]


def test_agent_planner_handles_search_requests() -> None:
    workspace = client.post(
        "/api/workspaces",
        json={
            "opportunity_id": "OPP-SEARCH",
            "name": "Vendor Research",
            "customer_name": "Enterprise Co",
        },
    ).json()

    response = client.post(
        "/api/agent/run",
        json={
            "workspace_id": workspace["id"],
            "instruction": "Search Alcatel-Lucent Enterprise and propose the product that meets the requirements.",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert "web_findings" in body["outputs"]


def test_product_catalog_search_tool() -> None:
    workspace = client.post(
        "/api/workspaces",
        json={
            "opportunity_id": "OPP-CAT",
            "name": "Catalog Lookup",
            "customer_name": "Network Co",
        },
    ).json()

    response = client.post(
        "/api/agent/run",
        json={
            "workspace_id": workspace["id"],
            "instruction": "Recommend an Alcatel-Lucent Enterprise wireless product for campus Wi-Fi.",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert "product_matches" in body["outputs"]
    assert body["outputs"]["product_matches"]
    assert body["outputs"]["product_matches"][0]["source_origin"] in {"local", "web", "hybrid"}


def test_cancel_agent_run_endpoint() -> None:
    workspace = client.post(
        "/api/workspaces",
        json={
            "opportunity_id": "OPP-CANCEL",
            "name": "Cancelable Run",
            "customer_name": "Ops Co",
        },
    ).json()

    accepted = client.post(
        "/api/agent/start",
        json={
            "workspace_id": workspace["id"],
            "instruction": "Summarize the tender and build a proposal package.",
        },
    )
    assert accepted.status_code == 200
    run_id = accepted.json()["run_id"]

    cancel_response = client.post(f"/api/agent/runs/{run_id}/cancel")
    assert cancel_response.status_code == 200
    assert cancel_response.json()["status"] in {"cancel_requested", "completed", "failed", "blocked", "cancelled"}


def test_delete_workspace() -> None:
    workspace = client.post(
        "/api/workspaces",
        json={
            "opportunity_id": "OPP-DELETE",
            "name": "Delete Me",
            "customer_name": "Transient Co",
        },
    ).json()

    response = client.delete(f"/api/workspaces/{workspace['id']}")
    assert response.status_code == 204

    missing = client.get(f"/api/workspaces/{workspace['id']}")
    assert missing.status_code == 404


def test_document_upload_and_delete() -> None:
    workspace = client.post(
        "/api/workspaces",
        json={
            "opportunity_id": "OPP-DOC",
            "name": "Document Intake",
            "customer_name": "Upload Co",
        },
    ).json()

    upload = client.post(
        "/api/documents/upload",
        data={
            "workspace_id": workspace["id"],
            "document_type": "RFP",
            "parsed_text": "",
        },
        files={
            "file": ("tender.txt", BytesIO(b"The solution shall support audit logging."), "text/plain"),
        },
    )
    assert upload.status_code == 200
    document = upload.json()
    assert document["filename"] == "tender.txt"
    assert "audit logging" in document["parsed_text"].lower()

    delete_response = client.delete(f"/api/documents/{document['id']}")
    assert delete_response.status_code == 200
    assert delete_response.json()["deleted"] is True


def test_office_and_pdf_extraction() -> None:
    tool = RealToolRegistry(db=None)

    pdf_bytes = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 144]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n4 0 obj<</Length 77>>stream\nBT\n/F1 18 Tf\n72 100 Td\n(Hello PDF extraction) Tj\n0 -24 Td\n(Role-based access control shall be supported.) Tj\nET\nendstream\nendobj\n5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\nxref\n0 6\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000115 00000 n \n0000000241 00000 n \n0000000368 00000 n \ntrailer<</Size 6/Root 1 0 R>>\nstartxref\n438\n%%EOF"
    pdf_text = tool._extract_text_from_bytes(filename="sample.pdf", raw_bytes=pdf_bytes)
    assert "Hello PDF extraction" in pdf_text
    assert "Role-based access control" in pdf_text

    doc = Document()
    doc.add_heading("Tender Response", level=1)
    doc.add_paragraph("The solution shall support audit logging and SSO.")
    doc_buffer = BytesIO()
    doc.save(doc_buffer)
    docx_text = tool._extract_text_from_bytes(filename="sample.docx", raw_bytes=doc_buffer.getvalue())
    assert "Tender Response" in docx_text
    assert "audit logging" in docx_text

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Requirements"
    worksheet.append(["ID", "Requirement"])
    worksheet.append(["R1", "The platform must provide implementation timeline assumptions"])
    xlsx_buffer = BytesIO()
    workbook.save(xlsx_buffer)
    xlsx_text = tool._extract_text_from_bytes(filename="sample.xlsx", raw_bytes=xlsx_buffer.getvalue())
    assert "Sheet: Requirements" in xlsx_text
    assert "implementation timeline assumptions" in xlsx_text

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Executive Overview"
    slide.placeholders[1].text = "The bidder should provide training and support services."
    pptx_buffer = BytesIO()
    presentation.save(pptx_buffer)
    pptx_text = tool._extract_text_from_bytes(filename="sample.pptx", raw_bytes=pptx_buffer.getvalue())
    assert "Executive Overview" in pptx_text
    assert "training and support services" in pptx_text


def test_tool_registry_selection(monkeypatch) -> None:
    get_settings.cache_clear()
    monkeypatch.setenv("PRESALES_OPENAI_ENABLED", "false")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("PRESALES_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    registry = build_tool_registry(db=None)
    assert isinstance(registry, RealToolRegistry)

    get_settings.cache_clear()
    monkeypatch.setenv("PRESALES_OPENAI_ENABLED", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-5")
    registry = build_tool_registry(db=None)
    assert isinstance(registry, OpenAIToolRegistry)
    get_settings.cache_clear()
