from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.solution import SolutionGenerateRequest, SolutionOptionRead
from app.services.platform import PlatformService


router = APIRouter()


@router.post("/generate", response_model=list[SolutionOptionRead])
def generate_solutions(payload: SolutionGenerateRequest, db: Session = Depends(get_db)) -> list[SolutionOptionRead]:
    return PlatformService(db).generate_solution_options(payload)
