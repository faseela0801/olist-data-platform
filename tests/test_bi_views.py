"""Integration tests for the bi views that Power BI reads."""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError, ProgrammingError

from config import get_db_url
from run_analysis import load_queries, run_query

# Totals taken from the Phase 5 analysis output (docs/analysis_results.txt)
TOTAL_REVENUE = 13_494_400.74
SALE_ORDERS = 98_199
CUSTOMERS_WITH_ORDERS = 94_983
REPEAT_CUSTOMERS = 2_887
ALL_CUSTOMERS = 96_096
DELIVERED_MEASURABLE = 96_470
LATE_ORDERS = 6_534
ALL_ORDERS = 99_441

DW_TABLES = ["dim_date", "dim_customer", "dim_seller", "dim_product",
             "fact_orders", "fact_order_items", "fact_payments"]


@pytest.fixture(scope="module")
def conn():
    engine = create_engine(get_db_url())
    try:
        connection = engine.connect()
    except OperationalError:
        engine.dispose()
        pytest.skip("PostgreSQL is not reachable")

    try:
        try:
            rows = connection.exec_driver_sql(
                "SELECT count(*) FROM bi.fact_orders").scalar()
        except ProgrammingError:
            connection.rollback()
            pytest.skip("bi views do not exist; run sql/30_create_bi_views.sql")
        if not rows:
            pytest.skip("Warehouse is empty")
        yield connection
    finally:
        connection.close()
        engine.dispose()


def scalar(conn, query: str):
    return conn.exec_driver_sql(query).scalar()


def test_views_match_warehouse_row_counts(conn):
    for name in DW_TABLES:
        assert (scalar(conn, f"SELECT count(*) FROM bi.{name}")
                == scalar(conn, f"SELECT count(*) FROM dw.{name}")), name


def test_sale_orders_and_revenue(conn):
    assert scalar(conn, "SELECT count(*) FROM bi.fact_orders "
                        "WHERE is_sale_order") == SALE_ORDERS

    orders_revenue = float(scalar(conn, "SELECT sum(items_revenue) "
                                        "FROM bi.fact_orders WHERE is_sale_order"))
    items_revenue = float(scalar(conn, "SELECT sum(price) "
                                       "FROM bi.fact_order_items "
                                       "WHERE is_revenue_order"))
    assert orders_revenue == pytest.approx(TOTAL_REVENUE, abs=0.01)
    assert items_revenue == pytest.approx(TOTAL_REVENUE, abs=0.01)


def test_sale_order_numbering_and_order_type(conn):
    assert scalar(conn, "SELECT count(*) FROM bi.fact_orders "
                        "WHERE order_type = 'New customer'") == CUSTOMERS_WITH_ORDERS
    assert scalar(conn, "SELECT count(*) FROM bi.fact_orders "
                        "WHERE order_type = 'Returning customer'"
                  ) == SALE_ORDERS - CUSTOMERS_WITH_ORDERS
    assert scalar(conn, "SELECT count(*) FROM bi.fact_orders "
                        "WHERE is_sale_order <> (sale_order_number IS NOT NULL)") == 0

    # The last order number of each customer equals their lifetime order count.
    mismatches = scalar(conn, """
        SELECT count(*)
        FROM (SELECT customer_key, max(sale_order_number) AS last_number
              FROM bi.fact_orders
              WHERE sale_order_number IS NOT NULL
              GROUP BY customer_key) n
        JOIN bi.dim_customer c ON c.customer_key = n.customer_key
        WHERE c.lifetime_orders <> n.last_number
    """)
    assert mismatches == 0

    # Item rows of revenue orders always know their order type.
    assert scalar(conn, "SELECT count(*) FROM bi.fact_order_items "
                        "WHERE is_revenue_order AND order_type IS NULL") == 0


def test_customer_lifetime_attributes(conn):
    assert scalar(conn, "SELECT count(*) FROM bi.dim_customer") == ALL_CUSTOMERS
    assert scalar(conn, "SELECT count(*) FROM bi.dim_customer "
                        "WHERE lifetime_orders >= 1") == CUSTOMERS_WITH_ORDERS
    assert scalar(conn, "SELECT count(*) FROM bi.dim_customer "
                        "WHERE lifetime_orders >= 2") == REPEAT_CUSTOMERS
    assert float(scalar(conn, "SELECT sum(lifetime_revenue) FROM bi.dim_customer")
                 ) == pytest.approx(TOTAL_REVENUE, abs=0.01)
    assert scalar(conn, "SELECT count(*) FROM bi.dim_customer "
                        "WHERE segment IS NULL") == 0
    assert scalar(conn, "SELECT count(*) FROM bi.dim_customer "
                        "WHERE segment = 'No qualifying orders'"
                  ) == ALL_CUSTOMERS - CUSTOMERS_WITH_ORDERS


def test_delivery_outcomes(conn):
    counts = dict(conn.exec_driver_sql(
        "SELECT delivery_outcome, count(*) FROM bi.fact_orders GROUP BY 1"
    ).fetchall())

    assert counts["Late"] == LATE_ORDERS
    assert counts["On time"] + counts["Late"] == DELIVERED_MEASURABLE
    assert sum(counts.values()) == ALL_ORDERS


def test_analysis_window(conn):
    assert scalar(conn, "SELECT count(*) FROM bi.dim_date "
                        "WHERE analysis_window = 'In window'") == 608
    assert scalar(conn, "SELECT min(full_date) FROM bi.dim_date "
                        "WHERE analysis_window = 'In window'") == date(2017, 1, 1)
    assert scalar(conn, "SELECT max(full_date) FROM bi.dim_date "
                        "WHERE analysis_window = 'In window'") == date(2018, 8, 31)


def test_segments_match_sql_query_12(conn):
    expected = run_query(conn, load_queries()["12_customer_segmentation"])
    expected_counts = {segment: int(customers) for segment, customers
                       in zip(expected["segment"], expected["customers"])}

    actual_counts = dict(conn.exec_driver_sql(
        "SELECT segment, count(*) FROM bi.dim_customer "
        "WHERE lifetime_orders >= 1 GROUP BY segment").fetchall())

    assert actual_counts == expected_counts