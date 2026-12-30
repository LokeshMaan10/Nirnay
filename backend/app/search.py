"""Find the passages of the documents that answer a question.

It only finds text. Nothing here decides, and the decision engine never uses it.
The passages and their numbers are made on the laptop by rag/build.py, one file per document.
Few passages, so they stay in memory: comparing a question with all of them takes no time.
"""

import json
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.ml import meaning

log = logging.getLogger("uvicorn.error")

FIRST = 5
# Below this similarity the answer is "not found". Chosen on rag/practice_questions.csv.
FOUND_FROM = 0.63
STOP = frozenset(
    "a an and are as at be been but by can could did do does for from get had has have how i if in "
    "is it its me my of on or our shall should so that the their them then there they this to was "
    "we what when where which who why will with would you your am not no after before".split()
)
ENDS = ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "ed", "es", "s", "e")


@dataclass(frozen=True)
class Passage:
    document: str  # nirnay (our policy) or rbi
    place: str  # the section or paragraph, such as "2.4" or "12(5)"
    title: str
    text: str


@dataclass(frozen=True)
class Found:
    passages: tuple[Passage, ...]  # the best ones first, also when is_found is false
    is_found: bool
    way: str  # meaning, or words when the search model is missing


_passages: list[Passage] = []
_numbers = np.zeros((0, 0), dtype=np.float32)
_words = None


def load(folder: Path, more: dict[str, str] | None = None) -> None:
    """All documents in the folder, and more of them by name, from the database. The RBI text is
    not in git, so on the server it comes from there. A file in the folder counts first."""
    global _passages, _numbers, _words
    passages, numbers = [], []
    texts = {
        path.stem.removeprefix("passages_"): path.read_text(encoding="utf-8")
        for path in folder.glob("passages_*.json")
    }
    for _, text in sorted({**(more or {}), **texts}.items()):
        saved = json.loads(text)
        passages += [Passage(**p) for p in saved["passages"]]
        numbers.append(np.array(saved["numbers"], dtype=np.float32))
    _passages = passages
    _numbers = np.vstack(numbers) if numbers else np.zeros((0, 0), dtype=np.float32)
    _words = Words([f"{p.title}. {p.text}" for p in passages]) if passages else None


def is_loaded() -> bool:
    return bool(_passages)


def rule(document: str, place: str) -> Passage | None:
    """One section, found by its number. A long one was cut into parts that overlap, and then
    this is the first part."""
    return next((p for p in _passages if (p.document, p.place) == (document, place)), None)


def search(question: str, first: int = FIRST) -> Found:
    if not _passages:
        return Found((), False, "words")
    scores, way = None, "meaning"
    if meaning.is_loaded():
        try:
            scores = _numbers @ meaning.of_question(question)
            is_found = bool(scores.max() >= FOUND_FROM)
        except Exception as exc:  # the word search still works
            log.error("The search model failed: %s", type(exc).__name__)
    if scores is None:
        scores, way = _words(question), "words"
        is_found = bool(scores.max() > 0)
    order = np.argsort(-scores, kind="stable")[:first]
    if way == "words":
        order = [i for i in order if scores[i] > 0]
    return Found(tuple(_passages[i] for i in order), is_found, way)


# ---------- the word search ----------


def _stem(word: str) -> str:
    for end in ENDS:
        if word.endswith(end) and len(word) - len(end) >= 3:
            return word[: -len(end)]
    return word


def words_in(text: str) -> list[str]:
    text = text.lower().replace(",", "")
    return [_stem(w) for w in re.findall(r"[a-z]+|\d+", text) if w not in STOP]


class Words:
    """BM25: rare words count more, and a long passage does not win just by being long."""

    K, B = 1.2, 0.75

    def __init__(self, texts: list[str]):
        self.size = len(texts)
        counts = [Counter(words_in(text)) for text in texts]
        sizes = [sum(c.values()) for c in counts]
        usual = sum(sizes) / len(sizes) or 1
        seen = Counter(word for c in counts for word in c)
        self.weights: dict[str, dict[int, float]] = {}
        for i, count in enumerate(counts):
            for word, n in count.items():
                rare = math.log(1 + (len(texts) - seen[word] + 0.5) / (seen[word] + 0.5))
                long = self.K * (1 - self.B + self.B * sizes[i] / usual)
                self.weights.setdefault(word, {})[i] = rare * n * (self.K + 1) / (n + long)

    def __call__(self, question: str) -> np.ndarray:
        scores = np.zeros(self.size)
        for word in set(words_in(question)):
            for i, weight in self.weights.get(word, {}).items():
                scores[i] += weight
        return scores
