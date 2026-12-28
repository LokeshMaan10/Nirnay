"""Intent model (version 1): what does the customer want?"""

import json
from dataclasses import dataclass
from pathlib import Path

_model = None
_threshold = None


@dataclass(frozen=True)
class IntentResult:
    available: bool
    intent: str | None = None
    confidence: float | None = None
    # False when an action was predicted with too little confidence: ask the customer.
    sure: bool = False


def load(folder: Path) -> None:
    global _model, _threshold
    # Imported here, so the app needs no memory for them when this model is switched off.
    import joblib
    import sklearn

    _model = _threshold = None  # if loading fails, no old model stays behind
    details = json.loads((folder / "intent.json").read_text(encoding="utf-8"))
    if details["scikit_learn"] != sklearn.__version__:
        raise RuntimeError("The model was trained with another scikit-learn version")
    # A joblib file can run code when it is opened. Only ever open our own file.
    model = joblib.load(folder / "intent.joblib")
    _threshold = float(details["threshold"])
    _model = model


def is_loaded() -> bool:
    return _model is not None


def classify(text: str) -> IntentResult:
    if _model is None:
        return IntentResult(available=False)
    confidences = _model.predict_proba([text])[0]
    best = confidences.argmax()
    intent, confidence = str(_model.classes_[best]), float(confidences[best])
    sure = intent == "other" or confidence >= _threshold
    return IntentResult(True, intent, confidence, sure)
