# Placeholder — implemented in Phase 5 (fpdf2 + uharfbuzz PDF generation)
from fastapi import APIRouter

router = APIRouter()


@router.get("/")
async def list_documents():
    return []
