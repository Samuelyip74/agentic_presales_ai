from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.proposal import ProposalArtifactRead, ProposalDraftRequest
from app.services.platform import PlatformService


router = APIRouter()


@router.post("/draft", response_model=ProposalArtifactRead)
def draft_proposal(payload: ProposalDraftRequest, db: Session = Depends(get_db)) -> ProposalArtifactRead:
    return PlatformService(db).draft_proposal_section(payload)
