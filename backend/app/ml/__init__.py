"""The three trained models, and the search model that others have trained."""

import logging
from pathlib import Path

from app.config import get_settings
from app.ml import attack, intent, meaning, risk

log = logging.getLogger("uvicorn.error")

# The repository root: on Render, a service can read files outside its root directory.
REPO = Path(__file__).resolve().parents[3]


def load_models(folder: Path = REPO / "models") -> None:
    """Load each model once, at startup. A model that can't be loaded never stops the app."""
    settings = get_settings()
    loaders = {
        # First, because loading it takes much more memory for a moment than it needs afterwards.
        "search": lambda: meaning.load(folder),
        "intent": lambda: intent.load(folder),
        "risk": lambda: risk.load(folder, settings.risk_model_version),
        "attack": lambda: attack.load(folder),
    }
    for name, load in loaders.items():
        if name not in settings.models:
            continue
        try:
            load()
        except Exception as exc:
            # The type is enough to find the problem. The app goes on without this model.
            log.error("The %s model could not be loaded: %s", name, type(exc).__name__)


def model_status() -> dict[str, str]:
    return {
        "intent": "ok" if intent.is_loaded() else "unavailable",
        "risk": "ok" if risk.is_loaded() else "unavailable",
        "attack": "ok" if attack.is_loaded() else "unavailable",
        "search": "ok" if meaning.is_loaded() else "unavailable",
    }
