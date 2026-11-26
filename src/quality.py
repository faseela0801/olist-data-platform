"""Data quality checks on the cleaned tables, run BEFORE anything is loaded.

Two severities:
  error   - the data is not safe to load; the pipeline stops.
  warning - something looks unusual; it is logged and reported, but the
            pipeline continues.

Warning thresholds come from the Phase 2 profile of the real dataset (for
example 775 of 99,441 orders have no items, about 0.8 percent) with generous
headroom, so a sudden jump is noticed but today's data does not trigger noise.
"""

from dataclasses import dataclass

import pandas as pd

from config import setup_logging
from load import TABLE_KEYS

logger = setup_logging()

ERROR = "error"
WARNING = "warning"


@dataclass(frozen=True)
class CheckResult:
    check: str
    table: str
    severity: str
    passed: bool
    detail: str


class DataQualityError(Exception):
    """Raised when at least one error-severity check fails."""


# --------------------------------------------------------------------------
# Expected structure (must match sql/01_create_staging_tables.sql)
# --------------------------------------------------------------------------
EXPECTED_COLUMNS = {
    "customers": ["customer_id", "customer_unique_id", "customer_zip_code_prefix",
                  "customer_city", "customer_state"],
    "sellers": ["seller_id", "seller_zip_code_prefix", "seller_city",
                "seller_state"],
    "geolocation": ["geolocation_zip_code_prefix", "geolocation_lat",
                    "geolocation_lng", "geolocation_city", "geolocation_state",
                    "source_row_count"],
    "categories": ["product_category_name", "product_category_name_english"],
    "products": ["product_id", "product_category_name", "product_name_length",
                 "product_description_length", "product_photos_qty",
                 "product_weight_g", "product_length_cm", "product_height_cm",
                 "product_width_cm", "product_category_name_english"],
    "orders": ["order_id", "customer_id", "order_status",
               "order_purchase_timestamp", "order_approved_at",
               "order_delivered_carrier_date", "order_delivered_customer_date",
               "order_estimated_delivery_date", "has_items", "has_payments",
               "is_revenue_order", "flag_missing_delivery_date",
               "flag_carrier_before_approval", "flag_delivery_before_carrier",
               "delivery_days", "delivery_delay_days", "is_late"],
    "order_items": ["order_id", "order_item_id", "product_id", "seller_id",
                    "shipping_limit_date", "price", "freight_value",
                    "line_total"],
    "payments": ["order_id", "payment_sequential", "payment_type",
                 "payment_installments", "payment_value", "flag_zero_value",
                 "flag_zero_installments"],
    "reviews": ["review_id", "order_id", "review_score",
                "review_comment_title", "review_comment_message",
                "review_creation_date", "review_answer_timestamp",
                "review_rank_in_order", "is_latest_review"],
}

# Columns declared NOT NULL in the staging tables.
REQUIRED_NON_NULL = {
    "customers": ["customer_id", "customer_unique_id"],
    "sellers": ["seller_id"],
    "geolocation": ["geolocation_zip_code_prefix", "source_row_count"],
    "categories": ["product_category_name", "product_category_name_english"],
    "products": ["product_id", "product_category_name",
                 "product_category_name_english"],
    "orders": ["order_id", "customer_id", "order_status",
               "order_purchase_timestamp", "order_estimated_delivery_date",
               "has_items", "has_payments", "is_revenue_order",
               "flag_missing_delivery_date", "flag_carrier_before_approval",
               "flag_delivery_before_carrier"],
    "order_items": ["order_id", "order_item_id", "product_id", "seller_id",
                    "price", "freight_value", "line_total"],
    "payments": ["order_id", "payment_sequential", "payment_type",
                 "payment_installments", "payment_value", "flag_zero_value",
                 "flag_zero_installments"],
    "reviews": ["review_id", "order_id", "review_score",
                "review_creation_date", "review_answer_timestamp",
                "review_rank_in_order", "is_latest_review"],
}

# (child table, child column, parent table, parent column)
REFERENCES = [
    ("orders", "customer_id", "customers", "customer_id"),
    ("order_items", "order_id", "orders", "order_id"),
    ("order_items", "product_id", "products", "product_id"),
    ("order_items", "seller_id", "sellers", "seller_id"),
    ("payments", "order_id", "orders", "order_id"),
    ("reviews", "order_id", "orders", "order_id"),
    ("products", "product_category_name", "categories", "product_category_name"),
]

# These tables must keep exactly the rows of the raw source.
SAME_COUNT_TABLES = ["customers", "sellers", "products", "orders",
                     "order_items", "payments", "reviews"]

# (table, column, rule, description). Nulls are ignored; the not-null check
# covers them.
RANGE_RULES = [
    ("reviews", "review_score", lambda s: s.between(1, 5), "between 1 and 5"),
    ("order_items", "price", lambda s: s > 0, "greater than 0"),
    ("order_items", "freight_value", lambda s: s >= 0, "0 or more"),
    ("payments", "payment_value", lambda s: s >= 0, "0 or more"),
    ("payments", "payment_installments", lambda s: s >= 0, "0 or more"),
    ("orders", "delivery_days", lambda s: s >= 0, "0 or more"),
]

KNOWN_ORDER_STATUSES = {"delivered", "shipped", "canceled", "unavailable",
                        "invoiced", "processing", "created", "approved"}


def _has(df: pd.DataFrame, columns: list[str]) -> bool:
    return all(c in df.columns for c in columns)


# --------------------------------------------------------------------------
# Error-severity checks
# --------------------------------------------------------------------------
def check_schema(clean: dict[str, pd.DataFrame]) -> list[CheckResult]:
    """Each cleaned table must have exactly the columns its staging table has."""
    results = []
    for table, columns in EXPECTED_COLUMNS.items():
        if table not in clean:
            results.append(CheckResult("schema", table, ERROR, False,
                                       "table is missing"))
            continue
        actual = set(clean[table].columns)
        expected = set(columns)
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        passed = not missing and not extra
        detail = ("columns match the staging table" if passed
                  else f"missing={missing} extra={extra}")
        results.append(CheckResult("schema", table, ERROR, passed, detail))
    return results


def check_required_not_null(clean: dict[str, pd.DataFrame]) -> list[CheckResult]:
    results = []
    for table, columns in REQUIRED_NON_NULL.items():
        if table not in clean:
            continue
        df = clean[table]
        absent = [c for c in columns if c not in df.columns]
        if absent:
            results.append(CheckResult("required_not_null", table, ERROR, False,
                                       f"required columns absent: {absent}"))
            continue
        null_counts = df[columns].isna().sum()
        bad = {c: int(n) for c, n in null_counts.items() if n}
        results.append(CheckResult(
            "required_not_null", table, ERROR, not bad,
            "no nulls in required columns" if not bad else f"null counts: {bad}"))
    return results


def check_duplicate_keys(clean: dict[str, pd.DataFrame]) -> list[CheckResult]:
    results = []
    for table, key in TABLE_KEYS.items():
        if table not in clean:
            continue
        df = clean[table]
        if not _has(df, key):
            results.append(CheckResult("unique_key", table, ERROR, False,
                                       f"key columns absent: {key}"))
            continue
        duplicates = int(df.duplicated(subset=key).sum())
        results.append(CheckResult("unique_key", table, ERROR, duplicates == 0,
                                   f"{duplicates:,} duplicate rows on {key}"))
    return results


def check_referential_integrity(clean: dict[str, pd.DataFrame]) -> list[CheckResult]:
    """Every foreign key value must exist in its parent table."""
    results = []
    for child, child_col, parent, parent_col in REFERENCES:
        if child not in clean or parent not in clean:
            continue
        name = f"{child}.{child_col} -> {parent}.{parent_col}"
        if (child_col not in clean[child].columns
                or parent_col not in clean[parent].columns):
            results.append(CheckResult("foreign_key", child, ERROR, False,
                                       f"{name}: column absent"))
            continue
        values = clean[child][child_col].dropna()
        orphans = int((~values.isin(clean[parent][parent_col])).sum())
        results.append(CheckResult("foreign_key", child, ERROR, orphans == 0,
                                   f"{name}: {orphans:,} orphan rows"))
    return results


def check_row_counts(raw: dict[str, pd.DataFrame],
                     clean: dict[str, pd.DataFrame]) -> list[CheckResult]:
    """Cleaning must not silently lose rows, and raw tables must not be empty."""
    results = []
    for name, df in raw.items():
        results.append(CheckResult("raw_not_empty", name, ERROR, len(df) > 0,
                                   f"{len(df):,} raw rows"))

    for table in SAME_COUNT_TABLES:
        if table in raw and table in clean:
            raw_rows, clean_rows = len(raw[table]), len(clean[table])
            results.append(CheckResult(
                "row_count_matches_raw", table, ERROR, raw_rows == clean_rows,
                f"raw={raw_rows:,} clean={clean_rows:,}"))

    if "category_translation" in raw and "categories" in clean:
        raw_rows, clean_rows = len(raw["category_translation"]), len(clean["categories"])
        results.append(CheckResult(
            "row_count_not_below_raw", "categories", ERROR,
            clean_rows >= raw_rows, f"raw={raw_rows:,} clean={clean_rows:,}"))

    zip_col = "geolocation_zip_code_prefix"
    if ("geolocation" in raw and "geolocation" in clean
            and zip_col in raw["geolocation"].columns):
        distinct_zips = int(raw["geolocation"][zip_col].nunique())
        clean_rows = len(clean["geolocation"])
        results.append(CheckResult(
            "one_row_per_zip", "geolocation", ERROR, distinct_zips == clean_rows,
            f"distinct raw zip prefixes={distinct_zips:,} clean rows={clean_rows:,}"))
    return results


def check_value_ranges(clean: dict[str, pd.DataFrame]) -> list[CheckResult]:
    results = []
    for table, column, rule, description in RANGE_RULES:
        if table not in clean or column not in clean[table].columns:
            continue
        values = clean[table][column].dropna()
        invalid = int((~rule(values)).sum())
        results.append(CheckResult(
            f"range:{column}", table, ERROR, invalid == 0,
            f"{invalid:,} values not {description}"))
    return results


# --------------------------------------------------------------------------
# Warning-severity checks
# --------------------------------------------------------------------------
def _share_check(check: str, table: str, count: int, total: int,
                 max_share: float) -> CheckResult:
    share = count / total if total else 0.0
    return CheckResult(
        check, table, WARNING, share <= max_share,
        f"{count:,} of {total:,} rows ({share:.2%}); limit {max_share:.2%}")


def check_anomalies(clean: dict[str, pd.DataFrame]) -> list[CheckResult]:
    """Known oddities from the Phase 2 profile. Warn if they grow noticeably."""
    results = []
    order_cols = ["has_items", "has_payments", "flag_missing_delivery_date",
                  "flag_carrier_before_approval", "flag_delivery_before_carrier",
                  "order_status"]
    if "orders" in clean and _has(clean["orders"], order_cols):
        orders = clean["orders"]
        total = len(orders)
        rules = [
            ("orders_without_items", ~orders["has_items"], 0.02),
            ("orders_without_payments", ~orders["has_payments"], 0.001),
            ("delivered_without_delivery_date",
             orders["flag_missing_delivery_date"], 0.001),
            ("carrier_pickup_before_approval",
             orders["flag_carrier_before_approval"], 0.05),
            ("delivery_before_carrier_pickup",
             orders["flag_delivery_before_carrier"], 0.01),
        ]
        for name, mask, limit in rules:
            results.append(_share_check(name, "orders", int(mask.sum()), total, limit))

        unknown = sorted(set(orders["order_status"].dropna()) - KNOWN_ORDER_STATUSES)
        results.append(CheckResult(
            "unknown_order_status", "orders", WARNING, not unknown,
            "all statuses known" if not unknown else f"unseen statuses: {unknown}"))

    if "products" in clean and _has(clean["products"], ["product_category_name"]):
        products = clean["products"]
        mask = products["product_category_name"].eq("unknown")
        results.append(_share_check("products_without_category", "products",
                                    int(mask.sum()), len(products), 0.05))
    return results


# --------------------------------------------------------------------------
# Running and reporting
# --------------------------------------------------------------------------
def _log_results(results: list[CheckResult]) -> None:
    for r in results:
        line = f"{r.table:12s} {r.check:34s} {r.detail}"
        if r.passed:
            logger.info("PASS | %s", line)
        elif r.severity == ERROR:
            logger.error("FAIL | %s", line)
        else:
            logger.warning("WARN | %s", line)


def run_all_checks(raw: dict[str, pd.DataFrame],
                   clean: dict[str, pd.DataFrame]) -> list[CheckResult]:
    results = []
    results += check_schema(clean)
    results += check_required_not_null(clean)
    results += check_duplicate_keys(clean)
    results += check_referential_integrity(clean)
    results += check_row_counts(raw, clean)
    results += check_value_ranges(clean)
    results += check_anomalies(clean)
    _log_results(results)
    return results


def summarize(results: list[CheckResult]) -> dict:
    """A small JSON-friendly summary (safe to store as an Airflow XCom)."""
    errors = [r for r in results if r.severity == ERROR and not r.passed]
    warnings = [r for r in results if r.severity == WARNING and not r.passed]
    return {
        "checks_run": len(results),
        "passed": sum(1 for r in results if r.passed),
        "errors_failed": len(errors),
        "warnings_failed": len(warnings),
        "error_details": [f"{r.table}: {r.check}: {r.detail}" for r in errors],
        "warning_details": [f"{r.table}: {r.check}: {r.detail}" for r in warnings],
    }


def raise_on_failures(results: list[CheckResult]) -> None:
    """Raise DataQualityError if any error-severity check failed."""
    errors = [r for r in results if r.severity == ERROR and not r.passed]
    if errors:
        lines = [f"  {r.table}: {r.check}: {r.detail}" for r in errors]
        raise DataQualityError(
            f"{len(errors)} data quality check(s) failed:\n" + "\n".join(lines))