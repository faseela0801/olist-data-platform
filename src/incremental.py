"""Incremental load logic: read the watermark and select rows to load.

The selection functions are pure pandas, so they are easy to unit test.
"""

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

CHILD_TABLES = ("order_items", "payments", "reviews")
DEFAULT_LOOKBACK_DAYS = 30


def get_watermark(engine: Engine) -> pd.Timestamp | None:
    """Latest purchase timestamp already in staging.orders, or None if empty."""
    with engine.connect() as conn:
        if conn.execute(text("SELECT to_regclass('staging.orders')")).scalar() is None:
            return None
        value = conn.execute(
            text("SELECT max(order_purchase_timestamp) FROM staging.orders")
        ).scalar()
    return None if value is None else pd.Timestamp(value)


def _restrict_to_orders(tables: dict[str, pd.DataFrame],
                        order_ids: set) -> dict[str, pd.DataFrame]:
    """Keep only the given orders and their items, payments and reviews.

    Dimension tables are returned untouched.
    """
    out = dict(tables)
    orders = tables["orders"]
    out["orders"] = orders[orders["order_id"].isin(order_ids)]
    for name in CHILD_TABLES:
        df = tables[name]
        out[name] = df[df["order_id"].isin(order_ids)]
    return out


def apply_as_of(tables: dict[str, pd.DataFrame], as_of: str) -> dict[str, pd.DataFrame]:
    """Simulate the source as it looked on a past date (inclusive).

    Used to demonstrate incremental loading with a static dataset.
    """
    cutoff = pd.Timestamp(as_of) + pd.Timedelta(days=1)
    orders = tables["orders"]
    ids = orders.loc[orders["order_purchase_timestamp"] < cutoff, "order_id"]
    return _restrict_to_orders(tables, set(ids))


def select_incremental(tables: dict[str, pd.DataFrame],
                       watermark: pd.Timestamp,
                       lookback_days: int = DEFAULT_LOOKBACK_DAYS
                       ) -> dict[str, pd.DataFrame]:
    """Keep orders purchased on or after (watermark - lookback_days)."""
    start = watermark - pd.Timedelta(days=lookback_days)
    orders = tables["orders"]
    ids = orders.loc[orders["order_purchase_timestamp"] >= start, "order_id"]
    return _restrict_to_orders(tables, set(ids))