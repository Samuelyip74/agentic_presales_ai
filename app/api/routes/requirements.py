from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.requirement import RequirementExtractionRequest, RequirementRead
from app.services.platform import PlatformService


router = APIRouter()


@router.post("/extract", response_model=list[RequirementRead])
def extract_requirements(payload: RequirementExtractionRequest, db: Session = Depends(get_db)) -> list[RequirementRead]:
    return PlatformService(db).extract_requirements(payload)


@router.get("/workspace/{workspace_id}", response_model=list[RequirementRead])
def list_requirements(workspace_id: str, db: Session = Depends(get_db)) -> list[RequirementRead]:
    return PlatformService(db).list_requirements(workspace_id)
