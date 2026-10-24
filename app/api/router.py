from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.agent import router as agent_router
from app.api.v1.audits import router as audits_router
from app.api.v1.badges import router as badges_router
from app.api.v1.documents import router as documents_router
from app.api.v1.github import router as github_router
from app.api.v1.mcp import router as mcp_router

api_v1_router = APIRouter()
api_v1_router.include_router(agent_router)
api_v1_router.include_router(audits_router)
api_v1_router.include_router(documents_router)
api_v1_router.include_router(github_router)
api_v1_router.include_router(mcp_router)
api_v1_router.include_router(badges_router)
