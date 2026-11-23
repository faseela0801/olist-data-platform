"""Tests for the extraction layer. The row counts come from the Phase 2
profile of the real dataset."""

import pytest

from extract import SOURCE_FILES, extract_all, extract_table

EXPECTED_ROWS = {
    "customers": 99_441,
    "geolocation": 1_000_163,
    "order_items": 112_650,
    "payments": 103_886,
    "reviews": 99_224,
    "orders": 99_441,
    "products": 32_951,
    "sellers": 3_095,
    "category_translation": 71,
}


def test_expected_rows_cover_all_tables():
    assert set(EXPECTED_ROWS) == set(SOURCE_FILES)


def test_extract_all_row_counts():
    tables = extract_all()
    for name, expected in EXPECTED_ROWS.items():
        assert len(tables[name]) == expected, name


def test_zip_prefixes_are_read_as_text():
    customers = extract_table("customers")
    assert customers["customer_zip_code_prefix"].map(type).eq(str).all()


def test_unknown_table_raises():
    with pytest.raises(KeyError):
        extract_table("not_a_table")


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        extract_table("orders", raw_dir=tmp_path)