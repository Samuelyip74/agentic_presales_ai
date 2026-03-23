import traceback
from threading import Thread

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.db.session import SessionLocal
from app.schemas.agent import AgentRunAccepted, AgentRunCancelResponse, AgentRunLogRead, AgentRunRequest, AgentRunResponse, AgentRunStatusRead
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


@router.post("/start", response_model=AgentRunAccepted)
def start_agent_run(payload: AgentRunRequest, db: Session = Depends(get_db)) -> AgentRunAccepted:
    platform = PlatformService(db)
    accepted = platform.create_agent_run(
        workspace_id=payload.workspace_id,
        user_id=payload.user_id,
        instruction=payload.instruction,
    )

    def worker() -> None:
        worker_db = SessionLocal()
        worker_platform = PlatformService(worker_db)
        orchestrator = AgentOrchestrator(
            db=worker_db,
            platform=worker_platform,
            tools=worker_platform.tools,
            approvals=ApprovalService(),
        )
        try:
            orchestrator.run(payload, run_id=accepted.run_id)
        except Exception as exc:
            worker_platform.update_agent_run(
                run_id=accepted.run_id,
                status="failed",
                summary=f"Run failed: {exc}",
                provider=worker_platform.provider_name(),
                warnings=[traceback.format_exc(limit=5)],
                current_action="Failed",
                completed=True,
            )
        finally:
            worker_db.close()

    Thread(target=worker, daemon=True).start()
    return accepted


@router.get("/runs/{run_id}", response_model=AgentRunStatusRead)
def get_run_status(run_id: str, db: Session = Depends(get_db)) -> AgentRunStatusRead:
    run = PlatformService(db).get_agent_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.post("/runs/{run_id}/cancel", response_model=AgentRunCancelResponse)
def cancel_run(run_id: str, db: Session = Depends(get_db)) -> AgentRunCancelResponse:
    run = PlatformService(db).cancel_agent_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.get("/runs/workspace/{workspace_id}/latest", response_model=AgentRunStatusRead)
def get_latest_run(workspace_id: str, db: Session = Depends(get_db)) -> AgentRunStatusRead:
    run = PlatformService(db).get_latest_agent_run(workspace_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.get("/logs/{workspace_id}", response_model=list[AgentRunLogRead])
def get_logs(workspace_id: str, db: Session = Depends(get_db)) -> list[AgentRunLogRead]:
    return PlatformService(db).list_agent_logs(workspace_id)
