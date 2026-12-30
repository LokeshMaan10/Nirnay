"""Make the files that the search reads: every passage with its 384 numbers.

python rag/build.py FOLDER_WITH_BANK_DOCUMENTS

models/passages_nirnay.json goes to GitHub. models/passages_rbi.json does not, because the text
belongs to the RBI. The two bank documents go to data/processed/rag, only for rag/compare.py.
"""

import dataclasses
import json
import sys
from pathlib import Path

import passages

ROOT = passages.ROOT
sys.path.insert(0, str(ROOT / "backend"))
MODELS, OFFLINE = ROOT / "models", ROOT / "data" / "processed" / "rag"


def main() -> None:
    from app.ml import meaning

    meaning.load(MODELS)
    folder = Path(sys.argv[1])
    sources = {
        "nirnay": passages.policy,
        "rbi": lambda: passages.rbi(folder / passages.RBI),
        "hdfc": lambda: passages.pages("hdfc", folder / passages.HDFC),
        "sbi": lambda: passages.pages("sbi", folder / passages.SBI),
    }
    OFFLINE.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[2:] or sources:
        found = sources[name]()
        # One at a time: a text next to a longer one would get slightly different numbers.
        rows = [meaning.of_passages([f"{p.title}. {p.text}"])[0] for p in found]
        saved = {
            "passages": [dataclasses.asdict(p) for p in found],
            "numbers": [[round(float(x), 5) for x in row] for row in rows],
        }
        path = (MODELS if name in ("nirnay", "rbi") else OFFLINE) / f"passages_{name}.json"
        path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        print(f"{path.name}: {len(found)} passages", flush=True)


if __name__ == "__main__":
    main()
