"""Loading layer: write cleaned DataFrames into the staging schema.

Design:
- Upserts (INSERT ... ON CONFLICT DO UPDATE) make loads idempotent.
- All tables load in ONE transaction: if anything fails, nothing is committed.
- Row counts are verified after each table.
- Values are converted to plain Python objects with missing values as None,
  so pandas NA/NaN/NaT become SQL NULL.
- Table and column names come from our own code, never from user input, and
  are still quoted through psycopg2.sql.Identifier.
"""

import time

import pandas as pd
from psycopg2 import sql
from psycopg2.extras import execute_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from config import get_db_url, setup_logging

logger = setup_logging()

STAGING_SCHEMA = "staging"
LOAD_TIMESTAMP_COLUMN = "etl_loaded_at"

# Output table name -> primary key columns. Order is the load order.
TABLE_KEYS = {
    "customers": ["customer_id"],
    "sellers": ["seller_id"],
    "geolocation": ["geolocation_zip_code_prefix"],
    "categories": ["product_category_name"],
    "products": ["product_id"],
    "orders": ["order_id"],
    "order_items": ["order_id", "order_item_id"],
    "payments": ["order_id", "payment_sequential"],
    "reviews": ["review_id", "order_id"],
}



def to_records(df: pd.DataFrame) -> list[tuple]:
    """Convert a DataFrame to plain Python values with missing values as None."""
    return [
        tuple(
            None if pd.isna(value) else (
                value.item() if hasattr(value, "item") else value
            )
            for value in row
        )
        for row in df.itertuples(index=False, name=None)
    ]



def upsert_dataframe(conn: Connection, schema: str, table: str,
                     df: pd.DataFrame, pk_cols: list[str],
                     page_size: int = 5000) -> int:
    """Insert rows; on primary-key conflict, update the existing row.

    The target table must have a column named etl_loaded_at, which is set to
    now() on every insert or update. Returns the number of rows sent.
    """
    missing = [c for c in pk_cols if c not in df.columns]
    if missing:
        raise KeyError(f"{table}: key columns missing from DataFrame: {missing}")
    if df.duplicated(subset=pk_cols).any():
        raise ValueError(f"{table}: duplicate keys in DataFrame; refusing to load")
    if df.empty:
        return 0

    columns = list(df.columns)
    update_cols = [c for c in columns if c not in pk_cols]
    assignments = [
        sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c))
        for c in update_cols
    ]
    assignments.append(
        sql.SQL("{c} = now()").format(c=sql.Identifier(LOAD_TIMESTAMP_COLUMN)))

    query = sql.SQL(
        "INSERT INTO {target} ({cols}) VALUES %s "
        "ON CONFLICT ({pk}) DO UPDATE SET {assign}"
    ).format(
        target=sql.Identifier(schema, table),
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in columns),
        pk=sql.SQL(", ").join(sql.Identifier(c) for c in pk_cols),
        assign=sql.SQL(", ").join(assignments),
    )

    cursor = conn.connection.cursor()
    try:
        execute_values(cursor, query.as_string(cursor), to_records(df),
                       page_size=page_size)
    finally:
        cursor.close()
    return len(df)


def count_rows(conn: Connection, schema: str, table: str) -> int:
    return conn.execute(
        text(f'SELECT count(*) FROM "{schema}"."{table}"')).scalar()


def load_all(engine: Engine, tables: dict[str, pd.DataFrame],
             strict_counts: bool = True) -> dict[str, int]:
    """Upsert every table into staging inside a single transaction.

    strict_counts=True  (full load): the table must hold exactly the rows sent.
    strict_counts=False (incremental): the table must hold at least the rows
    sent, because it legitimately contains rows from earlier loads.

    Returns the number of rows sent per table.
    """
    logger.info("Starting load into schema '%s' (strict_counts=%s)",
                STAGING_SCHEMA, strict_counts)
    started = time.perf_counter()
    rows_sent = {}

    with engine.begin() as conn:  # commits at the end, rolls back on any error
        for name, pk_cols in TABLE_KEYS.items():
            df = tables[name]
            t0 = time.perf_counter()
            sent = upsert_dataframe(conn, STAGING_SCHEMA, name, df, pk_cols)
            in_table = count_rows(conn, STAGING_SCHEMA, name)
            rows_sent[name] = sent
            logger.info("Loaded %-12s sent=%10s in_table=%10s (%.1fs)",
                        name, f"{sent:,}", f"{in_table:,}",
                        time.perf_counter() - t0)

            mismatch = (in_table != sent) if strict_counts else (in_table < sent)
            if mismatch:
                raise ValueError(
                    f"{name}: row count mismatch after load "
                    f"(sent {sent:,}, table has {in_table:,}). Rolling back."
                )

    logger.info("Load committed for %d tables in %.1fs",
                len(rows_sent), time.perf_counter() - started)
    return rows_sent


def main() -> None:
    from extract import extract_all
    from transform import transform_all

    engine = create_engine(get_db_url())
    load_all(engine, transform_all(extract_all()))


if __name__ == "__main__":
    main()