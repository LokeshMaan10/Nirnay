"""Put the RBI rules into the database, because their text is not in git.

First, on the laptop:   python rag/build.py FOLDER rbi      writes models/passages_rbi.json
Then, from backend/:    python scripts/load_documents.py    uses DATABASE_URL

Safe to run again: it replaces the old text. The server reads it when it starts.
"""

import json
import sys
from pathlib import Path

from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import get_engine
from app.models import Document

NAME = "rbi"  # the rules for all banks. Terms of other banks are never answers of Nirnay
FILE = Path(__file__).resolve().parents[2] / "models" / f"passages_{NAME}.json"


def main(path: Path = FILE) -> int:
    content = path.read_text(encoding="utf-8")
    saved = json.loads(content)
    passages = saved["passages"]
    if not passages or len(passages) != len(saved["numbers"]):
        raise SystemExit("This file is not complete")
    if {p["document"] for p in passages} != {NAME}:
        raise SystemExit("This file has another document in it")
    with Session(get_engine()) as db:
        db.merge(Document(name=NAME, content=content))
        db.commit()
    print(f"{len(passages)} passages are in the database. Restart the server to use them.")
    return len(passages)


if __name__ == "__main__":
    main()
