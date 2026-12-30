"""Compare ways of searching on the practice questions. Offline.

python rag/compare.py [POSTGRES_URL]        first: python rag/build.py FOLDER_WITH_BANK_DOCUMENTS
"""

import csv
import json
import sys
from pathlib import Path

import numpy as np
from build import MODELS, OFFLINE  # also makes the backend importable
from passages import Passage

QUESTIONS = Path(__file__).with_name("practice_questions.csv")
FIRST = 5


class Postgres:
    """The built-in text search. Any word may match, or long questions find nothing."""

    def __init__(self, url: str, texts: list[str]):
        import psycopg

        self.size, self.db = len(texts), psycopg.connect(url)
        self.db.execute("CREATE TEMP TABLE p (i int, v tsvector)")
        with self.db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO p VALUES (%s, to_tsvector('english', %s))", list(enumerate(texts))
            )

    def __call__(self, question: str) -> np.ndarray:
        scores = np.zeros(self.size)
        rows = self.db.execute(
            "WITH q AS (SELECT replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery q) "
            "SELECT i, ts_rank_cd(v, q, 1) FROM p, q WHERE v @@ q",
            (question,),
        )
        for i, score in rows:
            scores[i] = score
        return scores


def both(*scores: np.ndarray, k=60) -> np.ndarray:
    """Reciprocal rank fusion: only the order of each search counts, not its numbers."""
    total = np.zeros(len(scores[0]))
    for s in scores:
        place = np.empty(len(s))
        place[np.argsort(-s, kind="stable")] = np.arange(1, len(s) + 1)
        total += np.where(s > 0, 1 / (k + place), 0)
    return total


def is_right(passage: Passage, row: dict) -> bool:
    """A paragraph counts for its parts: 23 for 23(5), and 23(5) for 23. Not 23(4) for 23(5)."""
    if passage.document != row["document"]:
        return False
    return any(
        passage.place == p or passage.place.startswith(p + "(") or p.startswith(passage.place + "(")
        for p in row["place"].split(";")
    )


def saved(folder: Path, name: str) -> tuple[list[Passage], list[list[float]]]:
    data = json.loads((folder / f"passages_{name}.json").read_text(encoding="utf-8"))
    return [Passage(**p) for p in data["passages"]], data["numbers"]


def ranks_of(passages, asked, scores) -> list[int]:
    """The place of the first right passage for each question. 999: not found at all."""
    ranks = []
    for row, s in zip(asked, scores, strict=True):
        order = [i for i in np.argsort(-s, kind="stable") if s[i] > 0]
        ranks.append(next((k for k, i in enumerate(order, 1) if is_right(passages[i], row)), 999))
    return ranks


def main() -> None:
    from app.ml import meaning
    from app.search import Words

    meaning.load(MODELS)
    with QUESTIONS.open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    asked_as = {r["id"]: meaning.of_question(r["question"]) for r in rows}
    live = [saved(MODELS, name) for name in ("nirnay", "rbi")]
    bank = [saved(OFFLINE, name) for name in ("hdfc", "sbi")]
    for name, sources, documents in (
        ("live: Nirnay + RBI", live, ("nirnay", "rbi")),
        ("all four documents", live + bank, ("nirnay", "rbi", "hdfc")),
    ):
        passages = [p for found, _ in sources for p in found]
        numbers = np.array([row for _, found in sources for row in found])
        texts = [f"{p.title}. {p.text}" for p in passages]
        asked = [r for r in rows if r["document"] in documents]
        print(f"\n===== {name}: {len(passages)} passages, {len(asked)} questions =====")
        by_words = Words(texts)
        scores = {
            "words (BM25)": [by_words(r["question"]) for r in asked],
            "meaning": [numbers @ asked_as[r["id"]] for r in asked],
        }
        pairs = zip(*scores.values(), strict=True)
        scores["words + meaning"] = [both(w, m) for w, m in pairs]
        if len(sys.argv) > 1:
            postgres = Postgres(sys.argv[1], texts)
            scores["Postgres"] = [postgres(r["question"]) for r in asked]
        for way, found in scores.items():
            ranks = ranks_of(passages, asked, found)
            hit = [k <= FIRST for k in ranks]
            groups = []
            for document in documents:
                own = [h for h, r in zip(hit, asked, strict=True) if r["document"] == document]
                groups.append(f"{document} {sum(own)}/{len(own)}")
            missed = [r["id"] for h, r in zip(hit, asked, strict=True) if not h]
            print(
                f"{way:16} first {sum(k == 1 for k in ranks):2}  first five {sum(hit):2} of "
                f"{len(asked)} ({' · '.join(groups)})  missed {' '.join(missed)}"
            )
        if sources is live:
            best = [(s.max(), True) for s in scores["meaning"]]
            best += [((numbers @ asked_as[r["id"]]).max(), False) for r in rows if not r["place"]]
            total = len(best) - len(asked)
            for limit in np.arange(0.58, 0.72, 0.01):
                kept = sum(b >= limit for b, answer in best if answer)
                refused = sum(b < limit for b, answer in best if not answer)
                print(f"limit {limit:.2f}: {kept}/{len(asked)} kept, {refused}/{total} refused")


if __name__ == "__main__":
    main()
