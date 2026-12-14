"""Load the raw CSVs into a SQLite warehouse (data/processed/retail.db)."""
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
DB = ROOT / "data" / "processed" / "retail.db"


def build_dim_date(start: str, end: str) -> pd.DataFrame:
    d = pd.date_range(start, end, freq="D")
    return pd.DataFrame(
        dict(
            date_key=d.strftime("%Y-%m-%d"),
            year=d.year,
            quarter=d.quarter,
            month=d.month,
            month_name=d.strftime("%b"),
            year_month=d.strftime("%Y-%m"),
            week_of_year=d.isocalendar().week.values.astype(int),
            day_of_week=d.dayofweek,
            day_name=d.strftime("%a"),
            is_weekend=(d.dayofweek >= 5).astype(int),
        )
    )


def clean(df: pd.DataFrame, name: str) -> pd.DataFrame:
    """Basic data-quality pass: drop exact duplicates and report nulls."""
    before = len(df)
    df = df.drop_duplicates()
    nulls = df.isna().sum()
    nulls = nulls[nulls > 0]
    msg = f"  {name:<18} rows={len(df):>8,}"
    if before != len(df):
        msg += f"  dropped_dupes={before - len(df)}"
    if len(nulls):
        msg += f"  nulls={dict(nulls)}"
    print(msg)
    return df


def main():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.executescript((ROOT / "sql" / "schema.sql").read_text())

    tables = ["stores", "suppliers", "products", "sales", "inventory_weekly", "purchase_orders"]
    frames = {t: clean(pd.read_csv(RAW / f"{t}.csv"), t) for t in tables}

    sales = frames["sales"]
    # sanity checks
    assert (sales.quantity > 0).all(), "non-positive quantity"
    assert sales.product_id.isin(frames["products"].product_id).all(), "orphan product"
    assert sales.store_id.isin(frames["stores"].store_id).all(), "orphan store"

    dim_date = build_dim_date(sales.sale_date.min(), sales.sale_date.max())
    frames = {"dim_date": dim_date, **frames}
    print(f"  {'dim_date':<18} rows={len(dim_date):>8,}")

    for name, df in frames.items():
        df.to_sql(name, con, if_exists="append", index=False)
    con.commit()
    con.close()
    print(f"SQLite warehouse written to {DB.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
