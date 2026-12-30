from fastapi import APIRouter
from sqlalchemy import text

from app import agent, reader
from app.db import get_engine
from app.ml import model_status
from app.schemas import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """200 whenever the app is up. `db` and `models` say what is working.
    `reader` only says if it is switched on and has a key. Nothing is called."""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        db = "ok"
    except Exception:
        db = "down"
    return HealthResponse(
        status="ok",
        db=db,
        models=model_status(),
        reader="on" if reader.is_on() else "off",
        agent=agent.way(),
    )
