"""Insert three placeholder customers if the table is empty. Safe to run twice.

Run from backend/:  python scripts/seed_placeholder_customers.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.models import Customer  # noqa: E402


def main() -> None:
    with Session(get_engine()) as session:
        existing = session.scalar(select(func.count()).select_from(Customer))
        if existing:
            print(f"customers already has {existing} row(s); nothing inserted")
            return
        session.add_all(
            Customer(label=f"Placeholder customer {n}", is_placeholder=True) for n in (1, 2, 3)
        )
        session.commit()
        print("inserted 3 placeholder customers")


if __name__ == "__main__":
    main()
