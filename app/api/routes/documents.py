from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.document import DocumentDeleteResponse, DocumentRead, DocumentTextCreate
from app.services.platform import PlatformService


router = APIRouter()


@router.post("", response_model=DocumentRead)
def create_document(payload: DocumentTextCreate, db: Session = Depends(get_db)) -> DocumentRead:
    document = PlatformService(db).add_text_document(payload)
    if not document:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return document


@router.post("/upload", response_model=DocumentRead)
async def upload_document(
    workspace_id: str = Form(...),
    document_type: str = Form(...),
    uploaded_by: str = Form("system-user"),
    parsed_text: str = Form(""),
    file: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
) -> DocumentRead:
    document = await PlatformService(db).add_uploaded_document(
        workspace_id=workspace_id,
        document_type=document_type,
        uploaded_by=uploaded_by,
        upload=file,
        fallback_text=parsed_text,
    )
    if not document:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return document


@router.get("/workspace/{workspace_id}", response_model=list[DocumentRead])
def list_documents(workspace_id: str, db: Session = Depends(get_db)) -> list[DocumentRead]:
    return PlatformService(db).list_documents(workspace_id)


@router.get("/{document_id}", response_model=DocumentRead)
def get_document(document_id: str, db: Session = Depends(get_db)) -> DocumentRead:
    document = PlatformService(db).get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    return document


@router.delete("/{document_id}", response_model=DocumentDeleteResponse)
def delete_document(document_id: str, db: Session = Depends(get_db)) -> DocumentDeleteResponse:
    deleted = PlatformService(db).delete_document(document_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
    return DocumentDeleteResponse(deleted=True)
