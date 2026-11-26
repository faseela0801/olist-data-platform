"""Tests for the pipeline run logging and mode selection."""

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from config import get_db_url
from pipeline import decide_mode, logged_run


def test_decide_mode():
    assert decide_mode(False, None) == "full"
    assert decide_mode(True, pd.Timestamp("2018-01-01")) == "full"
    assert decide_mode(False, pd.Timestamp("2018-01-01")) == "incremental"


@pytest.fixture
def engine():
    engine = create_engine(get_db_url())
    try:
        engine.connect().close()
    except OperationalError:
        engine.dispose()
        pytest.skip("PostgreSQL is not reachable")
    yield engine
    engine.dispose()


def latest_run(engine):
    with engine.connect() as conn:
        return conn.exec_driver_sql(
            "SELECT run_id, status, error_message, rows_sent "
            "FROM etl.run_log ORDER BY run_id DESC LIMIT 1").fetchone()


def delete_run(engine, run_id):
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM etl.run_log WHERE run_id = %s",
                             (run_id,))


def test_logged_run_records_success(engine):
    def work(mode, watermark):
        return {"_test_marker": 1}

    assert logged_run(engine, work) == {"_test_marker": 1}

    row = latest_run(engine)
    try:
        assert row[1] == "success"
        assert row[3] == {"_test_marker": 1}
    finally:
        delete_run(engine, row[0])


def test_logged_run_records_failure_and_reraises(engine):
    def work(mode, watermark):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        logged_run(engine, work)

    row = latest_run(engine)
    try:
        assert row[1] == "failed"
        assert row[2] == "RuntimeError: boom"
    finally:
        delete_run(engine, row[0])