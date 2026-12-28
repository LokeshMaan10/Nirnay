from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Customer
from app.schemas import CustomerResponse

router = APIRouter()


@router.get("/customers", response_model=list[CustomerResponse])
def list_customers(db: Session = Depends(get_db)) -> list[Customer]:  # noqa: B008
    """The invented demo customers, for the picker. Old placeholder customers are left out."""
    return list(
        db.scalars(select(Customer).where(Customer.profile.is_not(None)).order_by(Customer.id))
    )
