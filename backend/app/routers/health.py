from pathlib import Path

from fastapi import APIRouter
from sqlalchemy import text

from app import agent, answers, reader
from app.db import get_engine
from app.ml import model_status
from app.schemas import HealthResponse

router = APIRouter()
PROCESS = Path("/proc/self/status")  # only on Linux


def memory_mb() -> dict[str, int]:
    """Real memory of this process in MB: now, and the most since the start. Render shows it only
    on paid plans. Empty where the system doesn't say it."""
    try:
        lines = dict(line.split(":", 1) for line in PROCESS.read_text().splitlines() if ":" in line)
        names = {"now": "VmRSS", "peak": "VmHWM"}
        return {k: int(lines[v].split()[0]) // 1024 for k, v in names.items() if v in lines}
    except (OSError, ValueError, IndexError):
        return {}


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """200 whenever the app is up. `db` and `models` say what is working.
    `reader` and `answers` only say if they are switched on and have a key. Nothing is called."""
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
        answers="on" if answers.can_write() else "off",
        agent=agent.way(),
        memory_mb=memory_mb(),
    )
