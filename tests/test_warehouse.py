"""Integration tests for the dw star schema. Run after building the warehouse."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError, ProgrammingError

from config import get_db_url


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
            rows = connection.execute(
                text("SELECT count(*) FROM dw.fact_orders")).scalar()
        except ProgrammingError:
            connection.rollback()
            pytest.skip("Warehouse tables do not exist yet")
        if not rows:
            pytest.skip("Warehouse is empty; run sql/11_load_dw.sql")
        yield connection
    finally:
        connection.close()
        engine.dispose()


def scalar(conn, query: str):
    return conn.execute(text(query)).scalar()


def test_row_counts_match_staging(conn):
    pairs = [
        ("dw.fact_orders", "staging.orders"),
        ("dw.fact_order_items", "staging.order_items"),
        ("dw.fact_payments", "staging.payments"),
        ("dw.dim_seller", "staging.sellers"),
        ("dw.dim_product", "staging.products"),
    ]
    for dw_table, staging_table in pairs:
        assert (scalar(conn, f"SELECT count(*) FROM {dw_table}")
                == scalar(conn, f"SELECT count(*) FROM {staging_table}")), dw_table


def test_dim_customer_is_one_row_per_person(conn):
    assert scalar(conn, "SELECT count(*) FROM dw.dim_customer") == 96_096
    assert scalar(conn, "SELECT count(DISTINCT customer_unique_id) "
                        "FROM dw.dim_customer") == 96_096


def test_revenue_reconciles_across_tables(conn):
    items_total = scalar(conn, "SELECT sum(price) FROM dw.fact_order_items")
    staging_total = scalar(conn, "SELECT sum(price) FROM staging.order_items")
    orders_total = scalar(conn, "SELECT sum(items_revenue) FROM dw.fact_orders")
    assert items_total == staging_total
    assert orders_total == items_total


def test_orders_without_items_have_zero_revenue(conn):
    assert scalar(conn, "SELECT count(*) FROM dw.fact_orders "
                        "WHERE item_count = 0") == 775
    assert scalar(conn, "SELECT count(*) FROM dw.fact_orders "
                        "WHERE item_count = 0 AND items_revenue <> 0") == 0


def test_item_status_matches_its_order(conn):
    mismatches = scalar(conn, """
        SELECT count(*)
        FROM dw.fact_order_items i
        JOIN dw.fact_orders o ON o.order_id = i.order_id
        WHERE i.order_status <> o.order_status
           OR i.is_revenue_order <> o.is_revenue_order
           OR i.customer_key <> o.customer_key
           OR i.purchase_date_key <> o.purchase_date_key
    """)
    assert mismatches == 0


def test_date_dimension_is_complete(conn):
    assert scalar(conn, "SELECT count(*) FROM dw.dim_date") == 1_096
    assert scalar(conn, "SELECT min(date_key) FROM dw.dim_date") == 20160101
    assert scalar(conn, "SELECT max(date_key) FROM dw.dim_date") == 20181231


def test_customer_order_numbers_start_at_one(conn):
    customers_with_revenue = scalar(conn, """
        SELECT count(DISTINCT customer_key) FROM dw.fact_orders
        WHERE is_revenue_order""")
    first_orders = scalar(conn, """
        SELECT count(*) FROM dw.fact_orders
        WHERE customer_order_number = 1""")
    assert first_orders == customers_with_revenue

    assert scalar(conn, """
        SELECT count(*) FROM dw.fact_orders
        WHERE is_revenue_order <> (customer_order_number IS NOT NULL)""") == 0


def test_reviews_are_summarized_per_order(conn):
    assert scalar(conn, "SELECT count(*) FROM dw.fact_orders "
                        "WHERE review_count > 0") == 98_673
    assert scalar(conn, "SELECT count(*) FROM dw.fact_orders "
                        "WHERE review_count > 0 AND review_score IS NULL") == 0