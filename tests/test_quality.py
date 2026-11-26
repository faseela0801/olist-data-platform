"""Tests for the data quality checks."""

import pandas as pd
import pytest

from extract import extract_all
from quality import (ERROR, WARNING, CheckResult, DataQualityError,
                     check_anomalies, check_duplicate_keys,
                     check_referential_integrity, check_required_not_null,
                     check_row_counts, check_schema, check_value_ranges,
                     raise_on_failures, run_all_checks, summarize)
from transform import transform_all

CUSTOMER_COLUMNS = ["customer_id", "customer_unique_id",
                    "customer_zip_code_prefix", "customer_city",
                    "customer_state"]


def customers_frame() -> pd.DataFrame:
    return pd.DataFrame({c: ["x"] for c in CUSTOMER_COLUMNS})


def customers_result(results):
    return [r for r in results if r.table == "customers"][0]


def test_schema_check_detects_missing_and_extra_columns():
    assert customers_result(check_schema({"customers": customers_frame()})).passed

    extra = customers_frame().assign(extra_col=1)
    result = customers_result(check_schema({"customers": extra}))
    assert not result.passed and "extra_col" in result.detail

    missing = customers_frame().drop(columns=["customer_city"])
    result = customers_result(check_schema({"customers": missing}))
    assert not result.passed and "customer_city" in result.detail

    nothing = check_schema({})
    assert len(nothing) == 9 and not any(r.passed for r in nothing)


def test_required_not_null_check_detects_nulls():
    good = pd.DataFrame({"customer_id": ["a", "b"],
                         "customer_unique_id": ["u1", "u2"]})
    bad = good.copy()
    bad.loc[1, "customer_unique_id"] = None

    assert all(r.passed for r in check_required_not_null({"customers": good}))
    result = check_required_not_null({"customers": bad})[0]
    assert not result.passed and "customer_unique_id" in result.detail


def test_duplicate_key_check_detects_duplicates():
    unique = pd.DataFrame({"seller_id": ["s1", "s2"]})
    duplicated = pd.DataFrame({"seller_id": ["s1", "s1"]})

    assert check_duplicate_keys({"sellers": unique})[0].passed
    result = check_duplicate_keys({"sellers": duplicated})[0]
    assert not result.passed and "1 duplicate" in result.detail


def test_referential_integrity_detects_orphans():
    orders = pd.DataFrame({"order_id": ["o1", "o2"],
                           "customer_id": ["c1", "c9"]})
    customers = pd.DataFrame({"customer_id": ["c1"]})

    result = check_referential_integrity(
        {"orders": orders, "customers": customers})[0]
    assert not result.passed and "1 orphan" in result.detail

    fixed = pd.DataFrame({"customer_id": ["c1", "c9"]})
    assert check_referential_integrity(
        {"orders": orders, "customers": fixed})[0].passed


def test_row_count_check_detects_data_loss():
    raw = {"orders": pd.DataFrame({"order_id": ["a", "b", "c"]})}
    clean = {"orders": pd.DataFrame({"order_id": ["a", "b"]})}

    bad = [r for r in check_row_counts(raw, clean) if not r.passed]
    assert [r.check for r in bad] == ["row_count_matches_raw"]
    assert all(r.passed for r in check_row_counts(raw, {"orders": raw["orders"]}))


def test_value_range_check_detects_invalid_values():
    clean = {
        "reviews": pd.DataFrame({"review_score": [1, 5, 6]}),
        "order_items": pd.DataFrame({"price": [10.0, 0.0],
                                     "freight_value": [1.0, -1.0]}),
    }
    failed = {r.check for r in check_value_ranges(clean) if not r.passed}
    assert failed == {"range:review_score", "range:price",
                      "range:freight_value"}


def test_anomaly_checks_produce_warnings_not_errors():
    orders = pd.DataFrame({
        "has_items": [False] * 5 + [True] * 5,
        "has_payments": [True] * 10,
        "flag_missing_delivery_date": [False] * 10,
        "flag_carrier_before_approval": [False] * 10,
        "flag_delivery_before_carrier": [False] * 10,
        "order_status": ["delivered"] * 9 + ["weird"],
    })
    results = check_anomalies({"orders": orders})
    failed = [r for r in results if not r.passed]

    assert {r.check for r in failed} == {"orders_without_items",
                                         "unknown_order_status"}
    assert all(r.severity == WARNING for r in failed)
    raise_on_failures(results)  # warnings never raise


def test_raise_on_failures_and_summary():
    warning = CheckResult("w", "t", WARNING, False, "odd")
    error = CheckResult("e", "t", ERROR, False, "broken")
    fine = CheckResult("ok", "t", ERROR, True, "good")

    raise_on_failures([warning, fine])
    with pytest.raises(DataQualityError):
        raise_on_failures([warning, error])

    summary = summarize([warning, error, fine])
    assert summary["checks_run"] == 3
    assert summary["passed"] == 1
    assert summary["errors_failed"] == 1
    assert summary["warnings_failed"] == 1
    assert summary["error_details"] == ["t: e: broken"]


@pytest.fixture(scope="module")
def real_data():
    raw = extract_all()
    return raw, transform_all(raw)


def test_real_data_passes_every_error_check(real_data):
    raw, clean = real_data
    results = run_all_checks(raw, clean)

    errors = [r for r in results if r.severity == ERROR and not r.passed]
    assert errors == [], [f"{r.table}: {r.check}: {r.detail}" for r in errors]
    assert len(results) > 0