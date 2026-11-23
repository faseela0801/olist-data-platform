"""Tests for the transformation layer."""

import pandas as pd
import pytest

from extract import extract_all
from transform import (
    transform_all,
    transform_categories,
    transform_geolocation,
    transform_orders,
    transform_products,
    transform_reviews,
)


# --------------------------------------------------------------------------
# Small synthetic tests: one rule each
# --------------------------------------------------------------------------
def make_orders(rows):
    columns = ["order_id", "customer_id", "order_status",
               "order_purchase_timestamp", "order_approved_at",
               "order_delivered_carrier_date", "order_delivered_customer_date",
               "order_estimated_delivery_date"]
    return pd.DataFrame(rows, columns=columns)


def test_orders_flags_and_delivery_metrics():
    orders = make_orders([
        # A: delivered on the estimated day (afternoon) -> NOT late
        ["A", "c1", "delivered", "2018-01-01 10:00:00", "2018-01-01 10:30:00",
         "2018-01-02 09:00:00", "2018-01-05 15:00:00", "2018-01-05 00:00:00"],
        # B: delivered 3 days after the estimate -> late
        ["B", "c2", "delivered", "2018-01-01 10:00:00", "2018-01-01 10:30:00",
         "2018-01-02 09:00:00", "2018-01-08 09:00:00", "2018-01-05 00:00:00"],
        # C: canceled, no dates
        ["C", "c3", "canceled", "2018-01-01 10:00:00", None, None, None,
         "2018-01-05 00:00:00"],
        # D: delivered but no delivery date
        ["D", "c4", "delivered", "2018-01-01 10:00:00", "2018-01-01 10:30:00",
         "2018-01-02 09:00:00", None, "2018-01-05 00:00:00"],
    ])
    items = pd.DataFrame({"order_id": ["A", "B", "D"]})
    payments = pd.DataFrame({"order_id": ["A", "B"]})

    out = transform_orders(orders, items, payments).set_index("order_id")

    assert len(out) == 4
    assert out.loc["A", "delivery_days"] == pytest.approx(4.21)
    assert out.loc["A", "is_late"] == False  # noqa: E712
    assert out.loc["B", "is_late"] == True   # noqa: E712
    assert out.loc["B", "delivery_delay_days"] == 3
    assert pd.isna(out.loc["C", "is_late"])
    assert pd.isna(out.loc["D", "delivery_days"])

    assert out["flag_missing_delivery_date"].to_dict() == {
        "A": False, "B": False, "C": False, "D": True}
    assert out["is_revenue_order"].to_dict() == {
        "A": True, "B": True, "C": False, "D": True}
    assert out["has_items"].to_dict() == {
        "A": True, "B": True, "C": False, "D": True}
    assert out["has_payments"].to_dict() == {
        "A": True, "B": True, "C": False, "D": False}


def test_orders_unparseable_date_raises():
    orders = make_orders([
        ["A", "c1", "delivered", "not a date", None, None, None,
         "2018-01-05 00:00:00"],
    ])
    with pytest.raises(ValueError):
        transform_orders(orders, pd.DataFrame({"order_id": []}),
                         pd.DataFrame({"order_id": []}))


def test_geolocation_collapses_to_one_row_per_zip():
    geo = pd.DataFrame({
        "geolocation_zip_code_prefix": ["1046", "1046", "99999"],
        "geolocation_lat": [-23.0, -24.0, -10.0],
        "geolocation_lng": [-46.0, -47.0, -50.0],
        "geolocation_city": ["Sao Paulo", "sao paulo", "Somewhere"],
        "geolocation_state": ["sp", "SP", "XX"],
    })
    out = transform_geolocation(geo).set_index("geolocation_zip_code_prefix")

    assert len(out) == 2
    assert out.loc["01046", "geolocation_lat"] == pytest.approx(-23.5)
    assert out.loc["01046", "source_row_count"] == 2
    assert out.loc["01046", "geolocation_city"] == "sao paulo"
    assert out.loc["01046", "geolocation_state"] == "SP"


def test_products_categories_and_renames():
    translation = pd.DataFrame({
        "product_category_name": ["beleza_saude"],
        "product_category_name_english": ["health_beauty"],
    })
    products = pd.DataFrame({
        "product_id": ["p1", "p2", "p3"],
        "product_category_name": ["beleza_saude", "pc_gamer", None],
        "product_name_lenght": [40.0, 50.0, None],
        "product_description_lenght": [300.0, 400.0, None],
        "product_photos_qty": [1.0, 2.0, None],
        "product_weight_g": [100.0, 200.0, None],
        "product_length_cm": [10.0, 20.0, None],
        "product_height_cm": [5.0, 6.0, None],
        "product_width_cm": [7.0, 8.0, None],
    })
    categories = transform_categories(translation)
    out = transform_products(products, categories).set_index("product_id")

    assert "product_name_length" in out.columns
    assert "product_name_lenght" not in out.columns
    assert out.loc["p1", "product_category_name_english"] == "health_beauty"
    assert out.loc["p2", "product_category_name_english"] == "pc_gamer"
    assert out.loc["p3", "product_category_name"] == "unknown"
    assert out.loc["p3", "product_category_name_english"] == "unknown"
    assert out["product_category_name_english"].notna().all()


def test_reviews_keeps_all_rows_and_flags_latest_per_order():
    reviews = pd.DataFrame({
        "review_id": ["r1", "r2", "r3"],
        "order_id": ["X", "X", "Y"],
        "review_score": [1, 5, 4],
        "review_comment_title": [None, "  ", "Great"],
        "review_comment_message": [None, None, "Good"],
        "review_creation_date": ["2018-01-01 00:00:00"] * 3,
        "review_answer_timestamp": ["2018-01-02 10:00:00",
                                    "2018-01-03 10:00:00",
                                    "2018-01-02 11:00:00"],
    })
    out = transform_reviews(reviews).set_index("review_id")

    assert len(out) == 3
    assert out["is_latest_review"].to_dict() == {
        "r1": False, "r2": True, "r3": True}
    assert pd.isna(out.loc["r2", "review_comment_title"])


# --------------------------------------------------------------------------
# Real-data tests. Expected values come from docs/data_profile*.txt
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def cleaned():
    return transform_all(extract_all())


def test_row_counts(cleaned):
    expected = {
        "customers": 99_441, "sellers": 3_095, "geolocation": 19_015,
        "categories": 74, "products": 32_951, "orders": 99_441,
        "order_items": 112_650, "payments": 103_886, "reviews": 99_224,
    }
    for name, rows in expected.items():
        assert len(cleaned[name]) == rows, name


def test_order_completeness_counts(cleaned):
    orders = cleaned["orders"]
    assert (~orders["has_items"]).sum() == 775
    assert (~orders["has_payments"]).sum() == 1
    assert orders["is_revenue_order"].sum() == 99_441 - 625 - 609


def test_order_flag_counts(cleaned):
    orders = cleaned["orders"]
    assert orders["flag_missing_delivery_date"].sum() == 8
    assert orders["flag_carrier_before_approval"].sum() == 1_359
    assert orders["flag_delivery_before_carrier"].sum() == 23


def test_payment_flag_counts(cleaned):
    payments = cleaned["payments"]
    assert payments["flag_zero_value"].sum() == 9
    assert payments["flag_zero_installments"].sum() == 2


def test_one_latest_review_per_reviewed_order(cleaned):
    reviews = cleaned["reviews"]
    assert reviews["is_latest_review"].sum() == 98_673
    assert reviews.loc[reviews["is_latest_review"], "order_id"].is_unique


def test_products_all_have_english_category(cleaned):
    assert cleaned["products"]["product_category_name_english"].notna().all()