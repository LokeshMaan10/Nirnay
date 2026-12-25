"""Load the Home Credit CSV files into a DuckDB file for the notebooks.

Run after make_split.py:  python analysis/load_data.py
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
RAW = (ROOT / "data/raw/home_credit").as_posix()
SPLIT = (ROOT / "data/splits/home_credit_split.csv").as_posix()
DATABASE = ROOT / "data/home_credit.duckdb"


def main():
    con = duckdb.connect(str(DATABASE))

    # sample_size=-1 reads the whole file before choosing column types. By default
    # DuckDB looks at the first rows only, and could guess a type wrongly.
    for table in ["application_train", "bureau", "previous_application"]:
        con.execute(
            f"CREATE OR REPLACE TABLE {table} AS "
            f"SELECT * FROM read_csv('{RAW}/{table}.csv', sample_size=-1)"
        )
    con.execute(
        f"CREATE OR REPLACE TABLE split AS SELECT * FROM read_csv('{SPLIT}')"
    )

    # The view is the safety catch: every query reads "app", and "app" holds only
    # train rows, so validation and test rows can't be used by accident.
    # Never query application_train directly: it holds all three splits.
    con.execute(
        """
        CREATE OR REPLACE VIEW app AS
        SELECT a.*
        FROM application_train AS a
        JOIN split AS s ON s.SK_ID_CURR = a.SK_ID_CURR
        WHERE s.split = 'train'
        """
    )

    for name in ["application_train", "bureau", "previous_application", "split", "app"]:
        rows = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        print(f"{name:<22}{rows:>10,} rows")

    # Checks: app must match the train split, with one row per person.
    rows, people = con.execute(
        "SELECT COUNT(*), COUNT(DISTINCT SK_ID_CURR) FROM app"
    ).fetchone()
    train = con.execute("SELECT COUNT(*) FROM split WHERE split = 'train'").fetchone()[0]
    print(f"app rows = train rows:     {rows == train}")
    print(f"SK_ID_CURR unique in app:  {rows == people}")
    if not rows == train == people:
        raise SystemExit("Check failed: app does not match the train split.")

    con.close()


if __name__ == "__main__":
    main()
