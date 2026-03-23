from fastapi import APIRouter

from app.api.routes import agent, bom, compliance, documents, health, proposal, requirements, solutions, workspaces


api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(workspaces.router, prefix="/workspaces", tags=["workspaces"])
api_router.include_router(documents.router, prefix="/documents", tags=["documents"])
api_router.include_router(requirements.router, prefix="/requirements", tags=["requirements"])
api_router.include_router(solutions.router, prefix="/solutions", tags=["solutions"])
api_router.include_router(compliance.router, prefix="/compliance", tags=["compliance"])
api_router.include_router(bom.router, prefix="/bom", tags=["bom"])
api_router.include_router(proposal.router, prefix="/proposal", tags=["proposal"])
api_router.include_router(agent.router, prefix="/agent", tags=["agent"])
