"""Tests for incremental selection and run logging."""

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from config import get_db_url
from incremental import apply_as_of, select_incremental
from run_log import finish_run, start_run


def make_tables():
    orders = pd.DataFrame({
        "order_id": ["a", "b", "c"],
        "order_purchase_timestamp": pd.to_datetime(
            ["2018-01-01 10:00:00", "2018-02-15 12:00:00", "2018-03-01 09:00:00"]),
    })
    return {
        "orders": orders,
        "order_items": pd.DataFrame({"order_id": ["a", "b", "b", "c"],
                                     "order_item_id": [1, 1, 2, 1]}),
        "payments": pd.DataFrame({"order_id": ["a", "b", "c"],
                                  "payment_sequential": [1, 1, 1]}),
        "reviews": pd.DataFrame({"order_id": ["a", "c"],
                                 "review_id": ["r1", "r2"]}),
        "customers": pd.DataFrame({"customer_id": ["x", "y"]}),
    }


def test_apply_as_of_includes_the_cutoff_day_and_follows_children():
    out = apply_as_of(make_tables(), "2018-02-15")

    assert list(out["orders"]["order_id"]) == ["a", "b"]
    assert len(out["order_items"]) == 3          # a:1, b:2
    assert list(out["payments"]["order_id"]) == ["a", "b"]
    assert list(out["reviews"]["order_id"]) == ["a"]
    assert len(out["customers"]) == 2            # dimensions untouched


def test_select_incremental_uses_lookback_window():
    watermark = pd.Timestamp("2018-03-01 09:00:00")
    out = select_incremental(make_tables(), watermark, lookback_days=30)

    # window starts 2018-01-30: order a (Jan 1) is outside, b and c inside
    assert list(out["orders"]["order_id"]) == ["b", "c"]
    assert len(out["order_items"]) == 3          # b:2, c:1
    assert list(out["reviews"]["order_id"]) == ["c"]
    assert len(out["customers"]) == 2


def test_select_incremental_can_return_nothing():
    out = select_incremental(make_tables(), pd.Timestamp("2030-01-01"), 30)

    assert out["orders"].empty
    assert out["order_items"].empty
    assert len(out["customers"]) == 2


def test_run_log_records_start_and_finish():
    engine = create_engine(get_db_url())
    try:
        engine.connect().close()
    except OperationalError:
        engine.dispose()
        pytest.skip("PostgreSQL is not reachable")

    run_id = start_run(engine, "full", None)
    try:
        finish_run(engine, run_id, "success", pd.Timestamp("2018-01-01"),
                   {"orders": 5}, None)
        with engine.connect() as conn:
            row = conn.exec_driver_sql(
                "SELECT status, load_mode, rows_sent, finished_at IS NOT NULL "
                "FROM etl.run_log WHERE run_id = %s", (run_id,)
            ).fetchone()
        assert row[0] == "success"
        assert row[1] == "full"
        assert row[2] == {"orders": 5}
        assert row[3] is True
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql("DELETE FROM etl.run_log WHERE run_id = %s",
                                 (run_id,))
        engine.dispose()