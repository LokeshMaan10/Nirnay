"""Split the documents into passages: the pieces of text that a search can find.

Our policy and the RBI rules: one passage for each numbered section or paragraph, so that an
answer can name its source exactly. The two bank documents, which are only used to test the
search, have no such numbers for all of their text: there it is pages, cut into pieces.
"""

import html
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RBI, HDFC, SBI = (
    "rbi_card_directions_2025.html",
    "hdfc_mitc_2026-12-21.pdf",
    "sbi_simplysave_pro_2020-12.pdf",
)
POLICY = ROOT / "docs" / "policy" / "nirnay-policy.md"
LONGEST = 220  # words; the search model reads about 380 words, the rest would be lost
PIECE, OVERLAP = 150, 30  # words, for pages


@dataclass(frozen=True)
class Passage:
    document: str  # nirnay, rbi, hdfc or sbi
    place: str  # "2.4", "12(5)" or a page number
    title: str
    text: str


def policy(path: Path = POLICY) -> list[Passage]:
    found, chapter = [], ""
    for block in re.split(r"\n(?=##)", path.read_text(encoding="utf-8")):
        head, _, body = block.partition("\n")
        if head.startswith("### "):
            place, title = head[4:].split(" ", 1)
            found.append(Passage("nirnay", place, f"{chapter}: {title}", " ".join(body.split())))
        elif head.startswith("## "):
            chapter = head[3:].split(" ", 1)[1]
    return found


def rbi(path: Path) -> list[Passage]:
    """The page has one <p> for each line. "12. text" starts a paragraph, "(5) text" a part."""
    page = path.read_text(encoding="utf-8", errors="replace")
    page = re.sub(r"(?is)<(script|style|sup).*?</\1>", " ", page)
    page = re.sub(r"(?i)<(/?table|/tr|br)[^>]*>", " ", page)
    chapter = title = number = ""
    parts: dict[str, list[tuple[str, str]]] = {}
    titles = {}
    page = page.partition("Chief General Manager")[0]  # after the signature: only footnotes
    for tag, attributes, inner in re.findall(r"(?is)<(p|td)\b([^>]*)>(.*?)</\1>", page):
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", inner)).split())
        if not text:
            continue
        if tag == "p" and "head" in attributes:
            if text.startswith("Chapter"):
                chapter, title = re.sub(r"^Chapter \w+\W+", "", text), ""
            else:
                title = re.sub(r"^([A-Z]\.|\d+)\s*", "", text)
            continue
        start = re.match(r"(\d{1,3})\.\s", text)
        # Only the next number starts a paragraph: a date or a list inside a text does not.
        if start and int(start[1]) == int(number or 0) + 1:
            number = start[1]
            titles[number] = ": ".join(t for t in (chapter, title) if t)
            parts[number] = [("", text[start.end() :])]
        elif number:
            part = re.match(r"\((\d{1,2})\)\s", text)
            parts[number].append((f"({part[1]})" if part else "", text))
    return [passage for n, lines in parts.items() for passage in _paragraph(n, titles[n], lines)]


def _paragraph(number: str, title: str, lines: list[tuple[str, str]]) -> list[Passage]:
    whole = " ".join(text for _, text in lines)
    if len(whole.split()) <= LONGEST:
        return [Passage("rbi", number, title, whole)]
    groups: list[tuple[str, list[str]]] = [("", [])]
    for part, text in lines:
        if part:
            groups.append((part, []))
        groups[-1][1].append(text)
    return [
        Passage("rbi", number + part, title, piece)
        for part, texts in groups
        for piece in _pieces(" ".join(texts), LONGEST, OVERLAP)
    ]


def pages(document: str, path: Path) -> list[Passage]:
    """Needs pdftotext, which comes with Git for Windows."""
    run = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True)
    run.check_returncode()
    return [
        Passage(document, str(number), f"Page {number}", piece)
        for number, page in enumerate(run.stdout.decode("utf-8").split("\f"), start=1)
        for piece in _pieces(" ".join(page.split()), PIECE, OVERLAP)
    ]


def _pieces(text: str, size: int, overlap: int) -> list[str]:
    words = text.split()
    if len(words) <= size:
        return [text] if words else []
    starts = range(0, len(words) - overlap, size - overlap)
    return [" ".join(words[start : start + size]) for start in starts]
