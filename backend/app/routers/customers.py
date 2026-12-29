from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.custom import CHOICES
from app.db import get_db
from app.models import Customer
from app.profiles import PROFILES
from app.schemas import ChoiceView, CustomerResponse, OptionView

router = APIRouter()


@router.get("/customers", response_model=list[CustomerResponse])
def list_customers(db: Session = Depends(get_db)) -> list[Customer]:  # noqa: B008
    """The invented demo customers, for the picker. The row for built customers and the old
    placeholder customers are left out."""
    return list(
        db.scalars(select(Customer).where(Customer.profile.in_(PROFILES)).order_by(Customer.id))
    )


@router.get("/custom-choices", response_model=list[ChoiceView])
def list_choices() -> list[ChoiceView]:
    """The form for an own invented customer. The page draws it and knows no values itself."""
    return [
        ChoiceView(
            name=name,
            label=choice.label,
            needs_fee=choice.needs_fee,
            options=[OptionView(value=v, label=label) for v, label in choice.options.items()],
        )
        for name, choice in CHOICES.items()
    ]
