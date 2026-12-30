import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError, SQLAlchemyError

from app import agent, documents, reader, search
from app.config import get_settings
from app.db import DatabaseNotConfiguredError
from app.ml import REPO, load_models
from app.routers import chat, customers, health, review
from app.service import NotFound, NotPossible

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_models()  # once, before the first request
    search.load(REPO / "models", documents.saved())
    agent.load()
    if reader.is_on():
        reader.client()  # nothing is sent yet
    yield


app = FastAPI(title="Nirnay API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


def _database_unavailable(request: Request, exc: Exception) -> JSONResponse:
    # Never echo the exception: it can contain the host name or connection string.
    return JSONResponse(status_code=503, content={"detail": "Service temporarily unavailable"})


for _exc in (OperationalError, InterfaceError, DatabaseNotConfiguredError):
    app.add_exception_handler(_exc, _database_unavailable)


@app.exception_handler(SQLAlchemyError)
def _database_error(request: Request, exc: Exception) -> JSONResponse:
    """Any other database error. The two above are more specific, so they win."""
    log.error("Database error: %s", type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong"})


@app.exception_handler(NotFound)
def _not_found(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": "Not found"})


@app.exception_handler(NotPossible)
def _not_possible(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc) or "Not possible any more"})


app.include_router(health.router)
app.include_router(customers.router)
app.include_router(chat.router)
app.include_router(review.router)
