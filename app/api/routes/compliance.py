from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.compliance import ComplianceBuildRequest, ComplianceItemRead
from app.services.platform import PlatformService


router = APIRouter()


@router.post("/build", response_model=list[ComplianceItemRead])
def build_compliance(payload: ComplianceBuildRequest, db: Session = Depends(get_db)) -> list[ComplianceItemRead]:
    return PlatformService(db).build_compliance_matrix(payload)
