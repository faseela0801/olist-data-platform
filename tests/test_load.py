"""Tests for the loading layer. Integration tests need PostgreSQL running."""

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from config import get_db_url
from load import to_records, upsert_dataframe

TEST_TABLE = "_test_upsert"


@pytest.fixture
def conn():
    engine = create_engine(get_db_url())
    try:
        connection = engine.connect()
    except OperationalError:
        engine.dispose()
        pytest.skip("PostgreSQL is not reachable")

    try:
        connection.exec_driver_sql(f"DROP TABLE IF EXISTS staging.{TEST_TABLE}")
        connection.exec_driver_sql(
            f"CREATE TABLE staging.{TEST_TABLE} ("
            "id INTEGER PRIMARY KEY, name TEXT, qty INTEGER, "
            "etl_loaded_at TIMESTAMPTZ NOT NULL DEFAULT now())")
        connection.commit()
        yield connection
    finally:
        connection.rollback()
        connection.exec_driver_sql(f"DROP TABLE IF EXISTS staging.{TEST_TABLE}")
        connection.commit()
        connection.close()
        engine.dispose()


def read_rows(conn):
    result = conn.exec_driver_sql(
        f"SELECT id, name, qty FROM staging.{TEST_TABLE} ORDER BY id")
    return [tuple(row) for row in result.fetchall()]


def test_to_records_turns_missing_values_into_none():
    df = pd.DataFrame({
        "a": [1, 2],
        "b": ["x", None],
        "c": pd.array([5, None], dtype="Int64"),
        "d": [1.5, float("nan")],
        "e": pd.to_datetime(["2018-01-01", None]),
    })
    records = to_records(df)

    assert records[0][0] == 1 and records[0][2] == 5
    assert records[1][1] is None
    assert records[1][2] is None
    assert records[1][3] is None
    assert records[1][4] is None


def test_upsert_is_idempotent_and_updates_changed_rows(conn):
    first = pd.DataFrame({
        "id": [1, 2, 3],
        "name": ["a", "b", None],
        "qty": pd.array([10, None, 30], dtype="Int64"),
    })
    upsert_dataframe(conn, "staging", TEST_TABLE, first, ["id"])
    assert read_rows(conn) == [(1, "a", 10), (2, "b", None), (3, None, 30)]

    # Loading the same data again must not create duplicates.
    upsert_dataframe(conn, "staging", TEST_TABLE, first, ["id"])
    assert len(read_rows(conn)) == 3

    # Changed row 2, new row 4: row 2 updated in place, row 4 inserted.
    second = pd.DataFrame({
        "id": [2, 4],
        "name": ["B", "d"],
        "qty": pd.array([20, 40], dtype="Int64"),
    })
    upsert_dataframe(conn, "staging", TEST_TABLE, second, ["id"])
    assert read_rows(conn) == [
        (1, "a", 10), (2, "B", 20), (3, None, 30), (4, "d", 40)]


def test_duplicate_keys_in_dataframe_are_rejected(conn):
    df = pd.DataFrame({"id": [1, 1], "name": ["a", "b"], "qty": [1, 2]})
    with pytest.raises(ValueError):
        upsert_dataframe(conn, "staging", TEST_TABLE, df, ["id"])