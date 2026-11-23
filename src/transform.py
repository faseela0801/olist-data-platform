"""Transformation layer: clean and enrich each source table.

Rules implemented here come from the Phase 2 profiling (docs/data_profile*.txt).
Principles:
- Never silently drop data. Odd records get a boolean flag_* column instead.
- Fail loudly: unparseable dates and duplicate keys raise errors.
- Each function takes raw DataFrames and returns a new cleaned DataFrame.
"""

import pandas as pd

from config import setup_logging

logger = setup_logging()

DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
UNKNOWN_CATEGORY = "unknown"
NON_REVENUE_STATUSES = ("canceled", "unavailable")

ORDER_DATE_COLUMNS = [
    "order_purchase_timestamp",
    "order_approved_at",
    "order_delivered_carrier_date",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
]

PRODUCT_RENAMES = {
    "product_name_lenght": "product_name_length",
    "product_description_lenght": "product_description_length",
}

# Categories missing from the source translation table (found in Phase 2).
# SUPPLEMENT: these English names are our own addition, not from Olist.
# Review them before publishing.
CATEGORY_TRANSLATION_SUPPLEMENT = {
    "pc_gamer": "pc_gamer",
    "portateis_cozinha_e_preparadores_de_alimentos":
        "portable_kitchen_and_food_preparers",
}


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def standardize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with lower-case, underscore-separated column names."""
    df = df.copy()
    df.columns = (df.columns.str.strip().str.lower()
                  .str.replace(r"\s+", "_", regex=True))
    return df


def _clean_text(s: pd.Series) -> pd.Series:
    """Strip whitespace and turn empty strings into missing values."""
    s = s.str.strip()
    return s.mask(s.eq(""))


def _pad_zip(s: pd.Series) -> pd.Series:
    """Brazilian zip prefixes are 5 digits; restore any lost leading zeros."""
    return s.str.strip().str.zfill(5)


def _parse_datetimes(df: pd.DataFrame, columns: list[str], table: str) -> None:
    """Convert columns to datetime in place; raise if parsing creates new nulls."""
    for col in columns:
        nulls_before = df[col].isna().sum()
        df[col] = pd.to_datetime(df[col], format=DATETIME_FORMAT, errors="coerce")
        nulls_after = df[col].isna().sum()
        if nulls_after != nulls_before:
            raise ValueError(
                f"{table}.{col}: {nulls_after - nulls_before} values could "
                f"not be parsed as datetimes"
            )


def assert_unique(df: pd.DataFrame, key_cols: list[str], table: str) -> None:
    """Raise if the given key columns are not unique or contain nulls."""
    if df[key_cols].isna().any(axis=1).any():
        raise ValueError(f"{table}: null values in key {key_cols}")
    duplicates = df.duplicated(subset=key_cols).sum()
    if duplicates:
        raise ValueError(f"{table}: {duplicates} duplicate rows on key {key_cols}")


# --------------------------------------------------------------------------
# Dimension-style tables
# --------------------------------------------------------------------------
def transform_customers(df: pd.DataFrame) -> pd.DataFrame:
    df = standardize_columns(df)
    df["customer_zip_code_prefix"] = _pad_zip(df["customer_zip_code_prefix"])
    df["customer_city"] = _clean_text(df["customer_city"]).str.lower()
    df["customer_state"] = _clean_text(df["customer_state"]).str.upper()
    df = df.drop_duplicates().reset_index(drop=True)
    assert_unique(df, ["customer_id"], "customers")
    return df


def transform_sellers(df: pd.DataFrame) -> pd.DataFrame:
    df = standardize_columns(df)
    df["seller_zip_code_prefix"] = _pad_zip(df["seller_zip_code_prefix"])
    df["seller_city"] = _clean_text(df["seller_city"]).str.lower()
    df["seller_state"] = _clean_text(df["seller_state"]).str.upper()
    df = df.drop_duplicates().reset_index(drop=True)
    assert_unique(df, ["seller_id"], "sellers")
    return df


def _mode(s: pd.Series):
    """Most frequent value in a group (first one if tied)."""
    modes = s.mode()
    return modes.iat[0] if len(modes) else pd.NA


def transform_geolocation(df: pd.DataFrame) -> pd.DataFrame:
    """Collapse ~1M coordinate rows to one row per zip prefix.

    Joining the raw table would multiply every customer by the number of
    rows sharing their prefix, inflating orders and revenue.
    """
    df = standardize_columns(df)
    df["geolocation_zip_code_prefix"] = _pad_zip(df["geolocation_zip_code_prefix"])
    df["geolocation_city"] = _clean_text(df["geolocation_city"]).str.lower()
    df["geolocation_state"] = _clean_text(df["geolocation_state"]).str.upper()

    out = (df.groupby("geolocation_zip_code_prefix", as_index=False)
           .agg(geolocation_lat=("geolocation_lat", "mean"),
                geolocation_lng=("geolocation_lng", "mean"),
                geolocation_city=("geolocation_city", _mode),
                geolocation_state=("geolocation_state", _mode),
                source_row_count=("geolocation_lat", "size")))
    assert_unique(out, ["geolocation_zip_code_prefix"], "geolocation")
    return out


def transform_categories(df: pd.DataFrame) -> pd.DataFrame:
    """Category translation table plus our supplement and an 'unknown' row."""
    df = standardize_columns(df)
    for col in df.columns:
        df[col] = _clean_text(df[col]).str.lower()

    extras = pd.DataFrame({
        "product_category_name":
            list(CATEGORY_TRANSLATION_SUPPLEMENT) + [UNKNOWN_CATEGORY],
        "product_category_name_english":
            list(CATEGORY_TRANSLATION_SUPPLEMENT.values()) + [UNKNOWN_CATEGORY],
    })
    extras = extras[~extras["product_category_name"]
                    .isin(df["product_category_name"])]

    out = pd.concat([df, extras], ignore_index=True)
    assert_unique(out, ["product_category_name"], "categories")
    return out


def transform_products(df: pd.DataFrame, categories: pd.DataFrame) -> pd.DataFrame:
    df = standardize_columns(df).rename(columns=PRODUCT_RENAMES)
    df["product_category_name"] = (_clean_text(df["product_category_name"])
                                   .str.lower().fillna(UNKNOWN_CATEGORY))

    rows_before = len(df)
    df = df.merge(categories, on="product_category_name", how="left")
    if len(df) != rows_before:
        raise ValueError("Category join changed the product row count")

    untranslated = df["product_category_name_english"].isna()
    if untranslated.any():
        logger.warning("%d products have a category with no English name; "
                       "falling back to the Portuguese name", untranslated.sum())
        df.loc[untranslated, "product_category_name_english"] = \
            df.loc[untranslated, "product_category_name"]

    for col in ["product_name_length", "product_description_length",
                "product_photos_qty"]:
        df[col] = df[col].astype("Int64")

    assert_unique(df, ["product_id"], "products")
    return df


# --------------------------------------------------------------------------
# Fact-style tables
# --------------------------------------------------------------------------
def transform_orders(orders: pd.DataFrame, items: pd.DataFrame,
                     payments: pd.DataFrame) -> pd.DataFrame:
    df = standardize_columns(orders)
    _parse_datetimes(df, ORDER_DATE_COLUMNS, "orders")
    df["order_status"] = _clean_text(df["order_status"]).str.lower()

    # Completeness indicators
    df["has_items"] = df["order_id"].isin(items["order_id"])
    df["has_payments"] = df["order_id"].isin(payments["order_id"])
    df["is_revenue_order"] = ~df["order_status"].isin(NON_REVENUE_STATUSES)

    # Data quality flags (rows are kept, never dropped)
    delivered = df["order_status"].eq("delivered")
    has_delivery_date = df["order_delivered_customer_date"].notna()
    df["flag_missing_delivery_date"] = delivered & ~has_delivery_date
    df["flag_carrier_before_approval"] = (
        df["order_delivered_carrier_date"] < df["order_approved_at"])
    df["flag_delivery_before_carrier"] = (
        df["order_delivered_customer_date"] < df["order_delivered_carrier_date"])

    # Delivery measures: only for delivered orders that have a delivery date
    measurable = delivered & has_delivery_date
    elapsed = (df["order_delivered_customer_date"]
               - df["order_purchase_timestamp"])
    df["delivery_days"] = (elapsed.dt.total_seconds() / 86400).round(2).where(measurable)

    delivered_day = df["order_delivered_customer_date"].dt.normalize()
    estimated_day = df["order_estimated_delivery_date"].dt.normalize()
    df["delivery_delay_days"] = ((delivered_day - estimated_day).dt.days
                                 .astype("Int64").where(measurable))
    df["is_late"] = (delivered_day > estimated_day).astype("boolean").where(measurable)

    assert_unique(df, ["order_id"], "orders")
    return df


def transform_order_items(df: pd.DataFrame) -> pd.DataFrame:
    df = standardize_columns(df)
    _parse_datetimes(df, ["shipping_limit_date"], "order_items")
    df["line_total"] = (df["price"] + df["freight_value"]).round(2)
    df = df.drop_duplicates().reset_index(drop=True)
    assert_unique(df, ["order_id", "order_item_id"], "order_items")
    return df


def transform_payments(df: pd.DataFrame) -> pd.DataFrame:
    df = standardize_columns(df)
    df["payment_type"] = _clean_text(df["payment_type"]).str.lower()
    df["flag_zero_value"] = df["payment_value"].eq(0)
    df["flag_zero_installments"] = df["payment_installments"].eq(0)
    df = df.drop_duplicates().reset_index(drop=True)
    assert_unique(df, ["order_id", "payment_sequential"], "payments")
    return df


def transform_reviews(df: pd.DataFrame) -> pd.DataFrame:
    """Keep every review; mark the most recent one per order."""
    df = standardize_columns(df)
    _parse_datetimes(df, ["review_creation_date", "review_answer_timestamp"],
                     "reviews")
    for col in ["review_comment_title", "review_comment_message"]:
        df[col] = _clean_text(df[col])

    df = df.drop_duplicates().reset_index(drop=True)
    assert_unique(df, ["review_id", "order_id"], "reviews")

    ranked = df.sort_values(["review_answer_timestamp", "review_id"],
                            ascending=False)
    df["review_rank_in_order"] = ranked.groupby("order_id").cumcount() + 1
    df["is_latest_review"] = df["review_rank_in_order"].eq(1)
    return df


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------
def transform_all(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Clean every table. Returns a dict keyed by output table name."""
    logger.info("Starting transformation")
    out = {}

    out["customers"] = transform_customers(tables["customers"])
    out["sellers"] = transform_sellers(tables["sellers"])
    out["geolocation"] = transform_geolocation(tables["geolocation"])
    out["categories"] = transform_categories(tables["category_translation"])
    out["products"] = transform_products(tables["products"], out["categories"])
    out["orders"] = transform_orders(tables["orders"], tables["order_items"],
                                     tables["payments"])
    out["order_items"] = transform_order_items(tables["order_items"])
    out["payments"] = transform_payments(tables["payments"])
    out["reviews"] = transform_reviews(tables["reviews"])

    for name, df in out.items():
        logger.info("Transformed %-12s %10s rows, %d columns",
                    name, f"{len(df):,}", df.shape[1])

    o = out["orders"]
    logger.info("Orders without items: %d | without payments: %d | "
                "non-revenue orders: %d",
                (~o["has_items"]).sum(), (~o["has_payments"]).sum(),
                (~o["is_revenue_order"]).sum())
    logger.info("Flags: missing_delivery_date=%d carrier_before_approval=%d "
                "delivery_before_carrier=%d",
                o["flag_missing_delivery_date"].sum(),
                o["flag_carrier_before_approval"].sum(),
                o["flag_delivery_before_carrier"].sum())
    logger.info("Transformation complete")
    return out


if __name__ == "__main__":
    from extract import extract_all

    transform_all(extract_all())