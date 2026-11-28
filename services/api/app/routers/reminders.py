# Placeholder routers — implemented in Phase 5
from fastapi import APIRouter

router = APIRouter()


@router.get("/")
async def list_reminders():
    return []
