"""
Phase 2: Data exploration for the Olist e-commerce dataset.

Run from the project root with the virtual environment active:
    python src/explore_data.py

This script only READS data. It never modifies the raw files.
"""

from pathlib import Path

import pandas as pd

RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"

FILES = {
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

# Columns that SHOULD uniquely identify a row in each table.
# geolocation has no natural key, so it is not listed.
EXPECTED_KEYS = {
    "customers": ["customer_id"],
    "orders": ["order_id"],
    "order_items": ["order_id", "order_item_id"],
    "payments": ["order_id", "payment_sequential"],
    "reviews": ["review_id"],
    "products": ["product_id"],
    "sellers": ["seller_id"],
    "category_translation": ["product_category_name"],
}

# (child table, child column, parent table, parent column)
RELATIONSHIPS = [
    ("orders", "customer_id", "customers", "customer_id"),
    ("order_items", "order_id", "orders", "order_id"),
    ("order_items", "product_id", "products", "product_id"),
    ("order_items", "seller_id", "sellers", "seller_id"),
    ("payments", "order_id", "orders", "order_id"),
    ("reviews", "order_id", "orders", "order_id"),
    ("products", "product_category_name",
     "category_translation", "product_category_name"),
]

ORDER_DATE_COLUMNS = [
    "order_purchase_timestamp",
    "order_approved_at",
    "order_delivered_carrier_date",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
]

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 50)


def section(title: str) -> None:
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)


def load_all(raw_dir: Path = RAW_DIR) -> dict:
    """Load every CSV into a dict of DataFrames; fail loudly if a file is missing."""
    missing = [name for name in FILES.values() if not (raw_dir / name).exists()]
    if missing:
        raise FileNotFoundError(f"Missing files in {raw_dir}: {missing}")
    return {table: pd.read_csv(raw_dir / filename)
            for table, filename in FILES.items()}


def profile_table(name: str, df: pd.DataFrame) -> None:
    """Print shape, dtypes, missing values and duplicate rows for one table."""
    print(f"\n--- {name} ---")
    print(f"Rows: {len(df):,} | Columns: {df.shape[1]}")

    summary = pd.DataFrame({
        "dtype": df.dtypes.astype(str),
        "nulls": df.isna().sum(),
        "null_pct": (df.isna().mean() * 100).round(2),
        "unique": df.nunique(),
    })
    print(summary)
    print(f"Fully duplicated rows: {df.duplicated().sum():,}")


def check_keys(tables: dict) -> None:
    """Check whether each expected primary key is unique and non-null."""
    for name, key_cols in EXPECTED_KEYS.items():
        df = tables[name]
        null_keys = df[key_cols].isna().any(axis=1).sum()
        dup_keys = df.duplicated(subset=key_cols).sum()
        status = "OK" if (null_keys == 0 and dup_keys == 0) else "PROBLEM"
        print(f"{name:22s} key={key_cols} "
              f"null_keys={null_keys:,} duplicate_keys={dup_keys:,} -> {status}")


def check_relationships(tables: dict) -> None:
    """Count child rows whose foreign key has no matching parent row."""
    for child, child_col, parent, parent_col in RELATIONSHIPS:
        child_values = tables[child][child_col].dropna()
        parent_values = set(tables[parent][parent_col].dropna())
        orphans = (~child_values.isin(parent_values)).sum()
        status = "OK" if orphans == 0 else "ORPHANS FOUND"
        print(f"{child}.{child_col} -> {parent}.{parent_col}: "
              f"orphans={orphans:,} -> {status}")

    orders = tables["orders"]
    no_items = (~orders["order_id"].isin(tables["order_items"]["order_id"])).sum()
    no_payments = (~orders["order_id"].isin(tables["payments"]["order_id"])).sum()
    no_reviews = (~orders["order_id"].isin(tables["reviews"]["order_id"])).sum()
    print(f"\nOrders with no items:    {no_items:,}")
    print(f"Orders with no payments: {no_payments:,}")
    print(f"Orders with no reviews:  {no_reviews:,}")


def check_dates(orders: pd.DataFrame) -> pd.DataFrame:
    """Parse order timestamp columns and report failures and ranges."""
    parsed = orders.copy()
    for col in ORDER_DATE_COLUMNS:
        before_nulls = parsed[col].isna().sum()
        parsed[col] = pd.to_datetime(parsed[col], errors="coerce")
        after_nulls = parsed[col].isna().sum()
        print(f"{col}: min={parsed[col].min()} max={parsed[col].max()} "
              f"| nulls before={before_nulls:,} after parse={after_nulls:,}")
    return parsed


def eda(tables: dict, orders: pd.DataFrame) -> None:
    """Exploratory analysis: statuses, grain, payments, reviews, customers."""
    print("\n--- Order status counts ---")
    print(orders["order_status"].value_counts())

    print("\n--- Missing delivery date by status (rows with NULL delivered date) ---")
    print(orders.groupby("order_status")["order_delivered_customer_date"]
          .apply(lambda s: s.isna().sum()))

    print("\n--- Orders per purchase month ---")
    print(orders["order_purchase_timestamp"].dt.to_period("M")
          .value_counts().sort_index())

    print("\n--- Grain check: rows per order ---")
    for name in ["order_items", "payments", "reviews"]:
        per_order = tables[name].groupby("order_id").size()
        print(f"\n{name}: rows per order")
        print(per_order.describe())

    print("\n--- Revenue reconciliation (all rows, no filtering) ---")
    items = tables["order_items"]
    payments = tables["payments"]
    items_total = (items["price"] + items["freight_value"]).sum()
    payments_total = payments["payment_value"].sum()
    print(f"Sum of price + freight (order_items): {items_total:,.2f}")
    print(f"Sum of payment_value (payments):      {payments_total:,.2f}")
    print(f"Difference:                           {payments_total - items_total:,.2f}")

    print("\n--- Payment types ---")
    print(payments["payment_type"].value_counts())

    print("\n--- Review scores ---")
    print(tables["reviews"]["review_score"].value_counts().sort_index())
    reviews = tables["reviews"]
    print(f"Reviews sharing a review_id with another row: "
          f"{reviews['review_id'].duplicated(keep=False).sum():,}")
    print(f"Orders with more than one review: "
          f"{(reviews.groupby('order_id').size() > 1).sum():,}")

    print("\n--- Customer identity: customer_id vs customer_unique_id ---")
    customers = tables["customers"]
    print(f"Distinct customer_id:        {customers['customer_id'].nunique():,}")
    print(f"Distinct customer_unique_id: {customers['customer_unique_id'].nunique():,}")
    orders_per_person = (orders.merge(customers, on="customer_id")
                         .groupby("customer_unique_id")["order_id"].nunique())
    print(f"People with 2+ orders: {(orders_per_person > 1).sum():,} "
          f"of {len(orders_per_person):,}")

    print("\n--- Products: missing category and translation gaps ---")
    products = tables["products"]
    print(f"Products with null category: {products['product_category_name'].isna().sum():,}")
    translated = set(tables["category_translation"]["product_category_name"])
    untranslated = (products["product_category_name"].dropna()
                    .loc[lambda s: ~s.isin(translated)].unique())
    print(f"Categories with no English translation: {list(untranslated)}")

    print("\n--- Geolocation: rows per zip prefix ---")
    print(tables["geolocation"].groupby("geolocation_zip_code_prefix")
          .size().describe())


def main() -> None:
    section("1. LOADING FILES")
    tables = load_all()
    for name, df in tables.items():
        print(f"Loaded {name:22s} {len(df):>10,} rows")

    section("2. TABLE PROFILES")
    for name, df in tables.items():
        profile_table(name, df)

    section("3. PRIMARY KEY CHECKS")
    check_keys(tables)

    section("4. RELATIONSHIP (FOREIGN KEY) CHECKS")
    check_relationships(tables)

    section("5. DATE PARSING")
    orders = check_dates(tables["orders"])

    section("6. EXPLORATORY ANALYSIS")
    eda(tables, orders)

    print("\nExploration complete. No files were modified.")


if __name__ == "__main__":
    main()