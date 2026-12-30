"""The attack detector: does a message look like an attempt to steer the system?

It helps the word rules in trust.py and can only make a decision stricter: a flagged message goes
to a person. Training and test: the folder attack/.
"""

import json
from pathlib import Path

_model = None
_threshold = None


def load(folder: Path) -> None:
    global _model, _threshold
    # Imported here, so the app needs no memory for them when this model is switched off.
    import joblib
    import sklearn

    _model = _threshold = None  # if loading fails, no old model stays behind
    details = json.loads((folder / "attack.json").read_text(encoding="utf-8"))
    if details["scikit_learn"] != sklearn.__version__:
        raise RuntimeError("The model was trained with another scikit-learn version")
    # A joblib file can run code when it is opened. Only ever open our own file.
    model = joblib.load(folder / "attack.joblib")
    _threshold = float(details["threshold"])
    _model = model


def is_loaded() -> bool:
    return _model is not None


def looks_like_attack(text: str) -> bool:
    """False without the model: then the word rules work alone."""
    if _model is None or not text.strip():
        return False
    return bool(_model.predict_proba([text])[0, 1] >= _threshold)
