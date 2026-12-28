from fastapi import APIRouter
from sqlalchemy import text

from app.db import get_engine
from app.ml import model_status
from app.schemas import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """200 whenever the app is up. `db` and `models` say what is working."""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        db = "ok"
    except Exception:
        db = "down"
    return HealthResponse(status="ok", db=db, models=model_status())
