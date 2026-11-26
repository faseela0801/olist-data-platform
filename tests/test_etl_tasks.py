"""Tests for the task functions used by the Airflow DAG."""

import pandas as pd
import pytest

from etl_tasks import (CLEAN_SUBDIR, RAW_SUBDIR, load_tables, run_extract,
                       run_quality, run_transform, save_tables)


def test_save_and_load_roundtrip_preserves_dtypes(tmp_path):
    df = pd.DataFrame({
        "text": ["a", None],
        "whole": pd.array([1, None], dtype="Int64"),
        "flag": pd.array([True, None], dtype="boolean"),
        "when": pd.to_datetime(["2018-01-01 10:00:00", None]),
        "number": [1.5, float("nan")],
    })
    save_tables({"demo": df}, tmp_path)

    pd.testing.assert_frame_equal(load_tables(tmp_path)["demo"], df)


def test_load_tables_rejects_missing_or_empty_directory(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_tables(tmp_path / "does_not_exist")
    with pytest.raises(FileNotFoundError):
        load_tables(tmp_path)


def test_extract_transform_quality_end_to_end(tmp_path):
    stage = tmp_path / "stage"

    raw_counts = run_extract(stage_dir=stage)
    assert raw_counts["orders"] == 99_441
    assert len(list((stage / RAW_SUBDIR).glob("*.pkl"))) == 9

    clean_counts = run_transform(stage_dir=stage)
    assert clean_counts["orders"] == 99_441
    assert clean_counts["geolocation"] == 19_015
    assert len(list((stage / CLEAN_SUBDIR).glob("*.pkl"))) == 9

    summary = run_quality(stage_dir=stage)
    assert summary["errors_failed"] == 0
    assert summary["checks_run"] > 0