"""Download the search model (67 MB) into models/search. Runs when the server is built.

python scripts/get_search_model.py       does nothing when the right files are there already

Always the same version, and checked: a changed file is never used.
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

VERSION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
FROM = f"https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q/resolve/{VERSION}/"
FILES = {
    "model.onnx": (
        "model_optimized.onnx",
        "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431",
    ),
    "tokenizer.json": (
        "tokenizer.json",
        "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    ),
}
FOLDER = Path(__file__).resolve().parents[2] / "models" / "search"


def is_right(path: Path, expected: str) -> bool:
    return path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == expected


def main() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, (source, expected) in FILES.items():
        path = FOLDER / name
        if is_right(path, expected):
            continue
        part = path.with_suffix(".part")
        try:
            with urllib.request.urlopen(FROM + source, timeout=60) as answer, part.open("wb") as f:
                while piece := answer.read(1 << 20):
                    f.write(piece)
        except OSError as exc:
            # Without the model the app uses the word search, so this must not stop a deployment.
            print(f"{name} could not be downloaded: {type(exc).__name__}", file=sys.stderr)
            return
        if not is_right(part, expected):
            part.unlink()
            print(f"{name} is not the expected file and was removed", file=sys.stderr)
            return
        part.replace(path)
        print(f"{name}: ready")


if __name__ == "__main__":
    main()
