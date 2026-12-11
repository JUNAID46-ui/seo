"""One router for the round 51 features, mounted in api/main.py."""
from fastapi import APIRouter

from api.ai_fixes import router as ai_fixes_router
from api.automation import router as automation_router
from api.insights import router as insights_router
from api.traffic import router as traffic_router
from api.visibility import router as visibility_router

router = APIRouter()
for r in (insights_router, automation_router, ai_fixes_router, traffic_router, visibility_router):
    router.include_router(r)
