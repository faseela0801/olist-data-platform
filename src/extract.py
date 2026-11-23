
"""Extraction layer: read raw CSV files into pandas DataFrames."""

from pathlib import Path

import pandas as pd

from config import RAW_DIR, setup_logging

logger = setup_logging()

SOURCE_FILES = {
    "customers": "olist_customers_dataset.csv",
    "geolocation": "olist_geolocation_dataset.csv",
    "order_items": "olist_order_items_dataset.csv",
    "payments": "olist_order_payments_dataset.csv",
    "reviews": "olist_order_reviews_dataset.csv",
    "orders": "olist_orders_dataset.csv",
    "products": "olist_products_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "category_translation": "product_category_name_translation.csv",
}

# These columns are identifiers, so read them as text.
TEXT_COLUMNS = {
    "customers": {"customer_zip_code_prefix": "str"},
    "geolocation": {"geolocation_zip_code_prefix": "str"},
    "sellers": {"seller_zip_code_prefix": "str"},
}


def extract_table(name: str, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    """Read one source table by its short name."""

    if name not in SOURCE_FILES:
        raise KeyError(
            f"Unknown table '{name}'. Valid: {list(SOURCE_FILES)}"
        )

    path = raw_dir / SOURCE_FILES[name]

    if not path.exists():
        raise FileNotFoundError(f"Source file not found: {path}")

    df = pd.read_csv(path, dtype=TEXT_COLUMNS.get(name))

    logger.info(
        "Extracted %-22s %10s rows, %d columns",
        name, f"{len(df):,}", df.shape[1]
    )

    return df


def extract_all(raw_dir: Path = RAW_DIR) -> dict[str, pd.DataFrame]:
    """Read every source table."""

    logger.info("Starting extraction from %s", raw_dir)

    tables = {
        name: extract_table(name, raw_dir)
        for name in SOURCE_FILES
    }

    logger.info("Extraction complete: %d tables", len(tables))

    return tables


if __name__ == "__main__":
    extract_all()
