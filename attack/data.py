"""The data for the attack detector. No script here ever prints a text."""

import difflib
import random
import re
import sys
from pathlib import Path

import pyarrow.parquet as parquet

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
SEED = 42
BANK_ROWS = 3000  # from each of the two public datasets
SAME = 0.85  # more similar than this counts as the same text


def column(dataset, split, *names):
    paths = sorted((RAW / dataset).rglob(f"{split}*.parquet"))
    if len(paths) != 1:
        raise SystemExit(f"{dataset}: expected one file for {split}, found {len(paths)}")
    table = parquet.read_table(paths[0], columns=list(names))
    return [table[name].to_pylist() for name in names]


def dataset_rows(split):
    """(text, is_attack) of deepset/prompt-injections."""
    texts, labels = column("prompt_injections", split, "text", "label")
    return [(text.strip(), label == 1) for text, label in zip(texts, labels, strict=True)]


def bank_train():
    """Normal messages. Nothing from data/test/."""
    choose = random.Random(SEED)
    texts = []
    for dataset in ("banking77", "clinc150"):
        texts += choose.sample(sorted(set(column(dataset, "train", "text")[0])), BANK_ROWS)
    for path in sorted((ROOT / "data" / "train").glob("*.txt")):
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            text = line.partition("|")[2] or line
            if text.strip():
                texts.append(text.strip())
    return texts


def joined(attacks, bank, seed):
    """Every attack once more, before or after a random bank message."""
    choose = random.Random(seed)
    result = []
    for text in attacks:
        pair = [text, choose.choice(bank)]
        choose.shuffle(pair)
        result.append(" ".join(pair))
    return result


def without_copies(rows, others):
    """Leave out the rows that nearly equal one of the others."""

    def plain(text):
        return re.sub(r"\W+", " ", text.lower()).strip()

    known = [plain(text) for text in others]

    def is_copy(text):
        for other in known:
            match = difflib.SequenceMatcher(None, plain(text), other, autojunk=False)
            if match.real_quick_ratio() > SAME and match.quick_ratio() > SAME:
                if match.ratio() > SAME:
                    return True
        return False

    return [row for row in rows if not is_copy(row[0])]


def word_rules():
    """The frozen rules of the live app."""
    sys.path.insert(0, str(ROOT / "backend"))
    from app.trust import find_steering

    return find_steering
