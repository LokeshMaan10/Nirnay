"""The search model: turns a text into 384 numbers. Texts that mean the same get similar numbers.

bge-small-en-v1.5 (MIT licence), run with onnxruntime, so the server needs no PyTorch. The file
is too big for git: scripts/get_search_model.py downloads it when the server is built.
"""

import ctypes
import sys
from pathlib import Path

import numpy as np

# Made for this model: a question gets these words in front, a passage does not.
QUESTION = "Represent this sentence for searching relevant passages: "
LONGEST = 512  # pieces of words

_model = None
_tokenizer = None


def load(folder: Path) -> None:
    global _model, _tokenizer
    # Imported here, so the app needs no memory for them when this model is switched off.
    import onnxruntime
    from tokenizers import Tokenizer

    _model = _tokenizer = None  # if loading fails, no old model stays behind
    tokenizer = Tokenizer.from_file(str(folder / "search" / "tokenizer.json"))
    tokenizer.enable_truncation(LONGEST)
    tokenizer.enable_padding()
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = False  # gives memory back after each question
    _model = onnxruntime.InferenceSession(
        str(folder / "search" / "model.onnx"), options, providers=["CPUExecutionProvider"]
    )
    _tokenizer = tokenizer
    _give_memory_back()


def _give_memory_back() -> None:
    """Loading leaves about 60 MB behind that Linux only takes back when asked."""
    if sys.platform == "linux":
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):
            pass  # another C library: then it just uses more memory


def is_loaded() -> bool:
    return _model is not None


def of_passages(texts: list[str]) -> np.ndarray:
    """One row for each text, with the length 1: then a product of two rows is their similarity."""
    coded = _tokenizer.encode_batch(texts)
    ids = np.array([c.ids for c in coded], dtype=np.int64)
    mask = np.array([c.attention_mask for c in coded], dtype=np.int64)
    inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
    first = _model.run(None, inputs)[0][:, 0]
    return first / np.linalg.norm(first, axis=1, keepdims=True)


def of_question(text: str) -> np.ndarray:
    return of_passages([QUESTION + text])[0]
