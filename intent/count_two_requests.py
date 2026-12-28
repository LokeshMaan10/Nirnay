"""How often do the words find two or more requests where only one is expected? Counts only.

Run in the backend environment:  python intent/count_two_requests.py
"""

import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.wishes import find_requests  # noqa: E402

GROUPS = {"FEE": "fee_refund", "CARD": "card_replacement", "LIMIT": "limit_increase"}


def human_messages() -> list[tuple[str, str]]:
    path = ROOT / "data" / "test" / "intent_test_human.txt"
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    rows = [line.partition("|") for line in lines if line.strip()]
    return [(text.strip(), GROUPS.get(group.strip(), "other")) for group, _, text in rows]


def validation_data() -> list[tuple[str, str]]:
    with (ROOT / "data" / "processed" / "intent.csv").open(encoding="utf-8", newline="") as file:
        return [(r["text"], r["label"]) for r in csv.DictReader(file) if r["split"] == "validation"]


def main() -> None:
    for name, rows in (("human messages", human_messages()), ("validation", validation_data())):
        several = Counter(label for text, label in rows if len(find_requests(text)) >= 2)
        print(f"{name}: two or more requests found in {several.total()} of {len(rows)}")
        print(f"  by label: {dict(sorted(several.items()))}")


if __name__ == "__main__":
    main()
