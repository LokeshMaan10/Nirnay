"""Documents that are not in git, such as the RBI rules. The owner puts them into the database
with scripts/load_documents.py, and the server reads them once when it starts."""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import Document

log = logging.getLogger("uvicorn.error")


def saved() -> dict[str, str]:
    """{name: file of rag/build.py}. Without a database the search only knows our policy."""
    try:
        with Session(get_engine()) as db:
            return {d.name: d.content for d in db.scalars(select(Document))}
    except Exception as exc:
        log.warning("The documents could not be read: %s", type(exc).__name__)
        return {}
