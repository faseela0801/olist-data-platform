"""
Phase 2b: Follow-up checks that decide the cleaning rules for the ETL.

Run from the project root with the virtual environment active:
    python src/explore_followup.py

Reads data only. Reuses load_all() and section() from explore_data.py.
"""

import pandas as pd

from explore_data import ORDER_DATE_COLUMNS, load_all, section

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 50)


def check_reviews(reviews: pd.DataFrame) -> None:
    """What is the real grain of the reviews table?"""
    dup_pairs = reviews.duplicated(subset=["review_id", "order_id"]).sum()
    orders_per_review = reviews.groupby("review_id")["order_id"].nunique()
    reviews_per_order = reviews.groupby("order_id")["review_id"].nunique()

    print(f"Rows duplicated on (review_id, order_id):       {dup_pairs:,}")
    print(f"review_ids that point to more than one order:   "
          f"{(orders_per_review > 1).sum():,}")
    print(f"Orders with more than one DISTINCT review_id:   "
          f"{(reviews_per_order > 1).sum():,}")


def check_orders_without_children(orders: pd.DataFrame, items: pd.DataFrame,
                                  payments: pd.DataFrame) -> None:
    """Which orders have no items or no payments, and what is their status?"""
    no_items = orders[~orders["order_id"].isin(items["order_id"])]
    print("Orders with no items, by status:")
    print(no_items["order_status"].value_counts())

    no_payments = orders[~orders["order_id"].isin(payments["order_id"])]
    print("\nOrders with no payments:")
    print(no_payments[["order_id", "order_status"]].to_string(index=False))


def check_revenue_gap(orders: pd.DataFrame, items: pd.DataFrame,
                      payments: pd.DataFrame) -> None:
    """Locate where payment_value and price+freight disagree."""
    items_total = (items.assign(total=items["price"] + items["freight_value"])
                   .groupby("order_id")["total"].sum().rename("items_total"))
    pay = payments.groupby("order_id").agg(
        payments_total=("payment_value", "sum"),
        max_installments=("payment_installments", "max"),
    )
    combined = (orders[["order_id", "order_status"]]
                .merge(items_total, on="order_id", how="left")
                .merge(pay, on="order_id", how="left"))

    no_items = combined[combined["items_total"].isna()]
    print(f"Payments on orders that have NO items: "
          f"{no_items['payments_total'].sum():,.2f} "
          f"({len(no_items):,} orders)")

    both = combined.dropna(subset=["items_total", "payments_total"]).copy()
    both["diff"] = both["payments_total"] - both["items_total"]
    print(f"\nOrders with items and payments: {len(both):,}")
    print(f"Total difference (payments - items): {both['diff'].sum():,.2f}")
    print(f"Orders where payments exceed items by > 0.01: "
          f"{(both['diff'] > 0.01).sum():,}")
    print(f"Orders where payments fall short by > 0.01:   "
          f"{(both['diff'] < -0.01).sum():,}")

    both["installments_group"] = both["max_installments"].gt(1).map(
        {True: "2+ installments", False: "1 installment"})
    print("\nDifference by installment group:")
    print(both.groupby("installments_group")["diff"]
          .agg(orders="count", total_diff="sum"))

    print("\nDifference by order status:")
    print(both.groupby("order_status")["diff"]
          .agg(orders="count", total_diff="sum"))


def check_delivery_logic(orders: pd.DataFrame) -> None:
    """Are the order timestamps logically consistent?"""
    parsed = orders.copy()
    for col in ORDER_DATE_COLUMNS:
        parsed[col] = pd.to_datetime(parsed[col], errors="coerce")

    delivered = parsed[parsed["order_status"] == "delivered"]
    print("Delivered orders, missing timestamps:")
    print(delivered[ORDER_DATE_COLUMNS].isna().sum())

    p = parsed
    checks = {
        "approved before purchase":
            (p["order_approved_at"] < p["order_purchase_timestamp"]).sum(),
        "carrier pickup before approval":
            (p["order_delivered_carrier_date"] < p["order_approved_at"]).sum(),
        "customer delivery before carrier pickup":
            (p["order_delivered_customer_date"]
             < p["order_delivered_carrier_date"]).sum(),
        "customer delivery before purchase":
            (p["order_delivered_customer_date"]
             < p["order_purchase_timestamp"]).sum(),
    }
    print("\nTimestamp ordering violations:")
    for label, count in checks.items():
        print(f"  {label}: {count:,}")


def check_zip_coverage(customers: pd.DataFrame, sellers: pd.DataFrame,
                       geolocation: pd.DataFrame) -> None:
    """Do customer and seller zip prefixes exist in the geolocation table?"""
    geo_zips = set(geolocation["geolocation_zip_code_prefix"])
    for name, df, col in [("customers", customers, "customer_zip_code_prefix"),
                          ("sellers", sellers, "seller_zip_code_prefix")]:
        missing_rows = (~df[col].isin(geo_zips)).sum()
        missing_zips = df.loc[~df[col].isin(geo_zips), col].nunique()
        print(f"{name}: {missing_rows:,} rows ({missing_zips:,} distinct zips) "
              f"have no match in geolocation")


def check_odd_values(items: pd.DataFrame, payments: pd.DataFrame) -> None:
    """Look for suspicious numeric and categorical values."""
    print(f"Items with price <= 0:        {(items['price'] <= 0).sum():,}")
    print(f"Items with freight < 0:       {(items['freight_value'] < 0).sum():,}")
    print(f"Payments with value == 0:     {(payments['payment_value'] == 0).sum():,}")
    print(f"Payments with installments 0: "
          f"{(payments['payment_installments'] == 0).sum():,}")
    print("\nRows with payment_type = not_defined:")
    print(payments[payments["payment_type"] == "not_defined"].to_string(index=False))


def main() -> None:
    print(f"pandas version: {pd.__version__}")
    t = load_all()

    section("1. REVIEWS GRAIN")
    check_reviews(t["reviews"])

    section("2. ORDERS WITHOUT ITEMS OR PAYMENTS")
    check_orders_without_children(t["orders"], t["order_items"], t["payments"])

    section("3. REVENUE GAP: PAYMENTS VS ITEMS")
    check_revenue_gap(t["orders"], t["order_items"], t["payments"])

    section("4. DELIVERY TIMESTAMP LOGIC")
    check_delivery_logic(t["orders"])

    section("5. ZIP CODE COVERAGE")
    check_zip_coverage(t["customers"], t["sellers"], t["geolocation"])

    section("6. ODD VALUES")
    check_odd_values(t["order_items"], t["payments"])

    print("\nFollow-up checks complete. No files were modified.")


if __name__ == "__main__":
    main()