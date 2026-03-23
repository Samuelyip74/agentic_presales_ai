from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.bom import BomGenerateRequest, BomItemRead
from app.services.platform import PlatformService


router = APIRouter()


@router.post("/generate", response_model=list[BomItemRead])
def generate_bom(payload: BomGenerateRequest, db: Session = Depends(get_db)) -> list[BomItemRead]:
    return PlatformService(db).generate_bom(payload)
