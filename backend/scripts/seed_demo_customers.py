"""Add the invented demo customers that are missing. Safe to run at every start.

It never deletes a row, so older placeholder customers and their messages stay.
Run from backend/:  python scripts/seed_demo_customers.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.dialects.postgresql import insert  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.models import Customer  # noqa: E402
from app.profiles import PROFILES, full_label  # noqa: E402


def main() -> None:
    added = 0
    with Session(get_engine()) as session:
        for key in PROFILES:
            row = {"profile": key, "label": full_label(key), "is_placeholder": True}
            # If the profile exists already, only its label is brought up to date.
            result = session.scalar(
                insert(Customer)
                .values(**row)
                .on_conflict_do_update(index_elements=["profile"], set_={"label": row["label"]})
                .returning(Customer.id)
            )
            added += result is not None
        session.commit()
    print(f"{added} invented demo customers are ready")


if __name__ == "__main__":
    main()
