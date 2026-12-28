"""Risk model: decision support for a human reviewer. It decides nothing.

The scoring code is risk/explain.py, the same file the offline scripts use. It is opened
from its place in the repository, so there is no second copy that could drift apart.
"""

import importlib.util
from dataclasses import dataclass, field
from pathlib import Path

EXPLAIN = Path(__file__).resolve().parents[3] / "risk" / "explain.py"

_model = None


@dataclass(frozen=True)
class RiskResult:
    available: bool
    version: int | None = None
    probability: float | None = None
    band: str | None = None  # Low, Medium or High: only orders the review queue
    raises: list[str] = field(default_factory=list)
    lowers: list[str] = field(default_factory=list)
    note: str | None = None


def _scoring_code():
    spec = importlib.util.spec_from_file_location("nirnay_risk_explain", EXPLAIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load(folder: Path, version: int) -> None:
    global _model
    _model = None  # if loading fails, no old model stays behind
    _model = _scoring_code().RiskModel(version=version, folder=folder)


def is_loaded() -> bool:
    return _model is not None


def score(customer: dict) -> RiskResult:
    """customer: the features by name. Unknown ones may be left out."""
    if _model is None:
        return RiskResult(available=False)
    result = _model.explain(customer)
    return RiskResult(
        available=True,
        version=_model.version,
        probability=result["probability"],
        band=result["band"],
        raises=result["raises"],
        lowers=result["lowers"],
        note=result["note"],
    )
