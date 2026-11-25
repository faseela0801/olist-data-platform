"""Tests for the business-analysis queries."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError, ProgrammingError

from config import get_db_url
from run_analysis import load_queries, run_query

EXPECTED_QUERIES = [
    "01_total_revenue", "02_monthly_revenue", "03_yoy_growth",
    "04_top_products", "05_top_categories", "06_customer_lifetime_value",
    "07_repeat_customer_rate", "08_average_order_value",
    "09_regional_performance", "10_delivery_performance",
    "10b_review_score_by_delivery", "11_payment_analysis",
    "12_customer_segmentation",
]


def test_expected_queries_are_present():
    assert list(load_queries()) == EXPECTED_QUERIES


@pytest.fixture(scope="module")
def results():
    engine = create_engine(get_db_url())
    try:
        conn = engine.connect()
    except OperationalError:
        engine.dispose()
        pytest.skip("PostgreSQL is not reachable")

    try:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        try:
            rows = conn.exec_driver_sql(
                "SELECT count(*) FROM dw.fact_orders").scalar()
        except ProgrammingError:
            pytest.skip("Warehouse tables do not exist yet")
        if not rows:
            pytest.skip("Warehouse is empty; run sql/11_load_dw.sql")
        yield {name: run_query(conn, sql)
               for name, sql in load_queries().items()}
    finally:
        conn.rollback()
        conn.close()
        engine.dispose()


def test_every_query_returns_rows(results):
    for name, df in results.items():
        assert len(df) > 0, name


def test_revenue_reconciles_across_queries(results):
    total = float(results["01_total_revenue"]["total_revenue"].iloc[0])
    by_state = results["09_regional_performance"]["revenue"].astype(float).sum()
    by_month = results["02_monthly_revenue"]["revenue"].astype(float).sum()
    by_segment = results["12_customer_segmentation"]["total_revenue"].astype(float).sum()

    assert by_state == pytest.approx(total, abs=0.01)
    assert by_month == pytest.approx(total, abs=0.01)
    assert by_segment == pytest.approx(total, abs=0.01)


def test_rates_and_shares_are_valid(results):
    repeat = float(results["07_repeat_customer_rate"]["repeat_rate_pct"].iloc[0])
    assert 0 <= repeat <= 100

    late = results["10_delivery_performance"]["late_pct"].astype(float)
    assert late.between(0, 100).all()

    shares = results["12_customer_segmentation"]["customer_share_pct"].astype(float)
    assert shares.sum() == pytest.approx(100, abs=0.5)