from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.agent import AgentRunLogRead, AgentRunRequest, AgentRunResponse
from app.services.agent import AgentOrchestrator
from app.services.approvals import ApprovalService
from app.services.platform import PlatformService


router = APIRouter()


@router.post("/run", response_model=AgentRunResponse)
def run_agent(payload: AgentRunRequest, db: Session = Depends(get_db)) -> AgentRunResponse:
    platform = PlatformService(db)
    orchestrator = AgentOrchestrator(
        db=db,
        platform=platform,
        tools=platform.tools,
        approvals=ApprovalService(),
    )
    return orchestrator.run(payload)


@router.get("/logs/{workspace_id}", response_model=list[AgentRunLogRead])
def get_logs(workspace_id: str, db: Session = Depends(get_db)) -> list[AgentRunLogRead]:
    return PlatformService(db).list_agent_logs(workspace_id)
