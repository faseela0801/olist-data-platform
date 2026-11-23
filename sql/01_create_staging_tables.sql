-- Staging tables: cleaned copies of the source data, loaded by the ETL.
-- Primary keys enable idempotent upserts. No foreign keys here; referential
-- integrity is enforced in the dw schema and checked by the quality tests.
-- All timestamps are local Brazilian time as supplied by Olist (no timezone).

CREATE TABLE IF NOT EXISTS staging.customers (
    customer_id               TEXT PRIMARY KEY,
    customer_unique_id        TEXT NOT NULL,
    customer_zip_code_prefix  VARCHAR(5),
    customer_city             TEXT,
    customer_state            VARCHAR(2),
    etl_loaded_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.sellers (
    seller_id               TEXT PRIMARY KEY,
    seller_zip_code_prefix  VARCHAR(5),
    seller_city             TEXT,
    seller_state            VARCHAR(2),
    etl_loaded_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.geolocation (
    geolocation_zip_code_prefix  VARCHAR(5) PRIMARY KEY,
    geolocation_lat              DOUBLE PRECISION,
    geolocation_lng              DOUBLE PRECISION,
    geolocation_city             TEXT,
    geolocation_state            VARCHAR(2),
    source_row_count             INTEGER NOT NULL,
    etl_loaded_at                TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.categories (
    product_category_name          TEXT PRIMARY KEY,
    product_category_name_english  TEXT NOT NULL,
    etl_loaded_at                  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.products (
    product_id                     TEXT PRIMARY KEY,
    product_category_name          TEXT NOT NULL,
    product_name_length            INTEGER,
    product_description_length     INTEGER,
    product_photos_qty             INTEGER,
    product_weight_g               DOUBLE PRECISION,
    product_length_cm              DOUBLE PRECISION,
    product_height_cm              DOUBLE PRECISION,
    product_width_cm               DOUBLE PRECISION,
    product_category_name_english  TEXT NOT NULL,
    etl_loaded_at                  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.orders (
    order_id                       TEXT PRIMARY KEY,
    customer_id                    TEXT NOT NULL,
    order_status                   TEXT NOT NULL,
    order_purchase_timestamp       TIMESTAMP NOT NULL,
    order_approved_at              TIMESTAMP,
    order_delivered_carrier_date   TIMESTAMP,
    order_delivered_customer_date  TIMESTAMP,
    order_estimated_delivery_date  TIMESTAMP NOT NULL,
    has_items                      BOOLEAN NOT NULL,
    has_payments                   BOOLEAN NOT NULL,
    is_revenue_order               BOOLEAN NOT NULL,
    flag_missing_delivery_date     BOOLEAN NOT NULL,
    flag_carrier_before_approval   BOOLEAN NOT NULL,
    flag_delivery_before_carrier   BOOLEAN NOT NULL,
    delivery_days                  NUMERIC(10, 2),
    delivery_delay_days            INTEGER,
    is_late                        BOOLEAN,
    etl_loaded_at                  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staging.order_items (
    order_id             TEXT NOT NULL,
    order_item_id        INTEGER NOT NULL,
    product_id           TEXT NOT NULL,
    seller_id            TEXT NOT NULL,
    shipping_limit_date  TIMESTAMP,
    price                NUMERIC(10, 2) NOT NULL,
    freight_value        NUMERIC(10, 2) NOT NULL,
    line_total           NUMERIC(10, 2) NOT NULL,
    etl_loaded_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (order_id, order_item_id)
);

CREATE TABLE IF NOT EXISTS staging.payments (
    order_id                TEXT NOT NULL,
    payment_sequential      INTEGER NOT NULL,
    payment_type            TEXT NOT NULL,
    payment_installments    INTEGER NOT NULL,
    payment_value           NUMERIC(10, 2) NOT NULL,
    flag_zero_value         BOOLEAN NOT NULL,
    flag_zero_installments  BOOLEAN NOT NULL,
    etl_loaded_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (order_id, payment_sequential)
);

CREATE TABLE IF NOT EXISTS staging.reviews (
    review_id                TEXT NOT NULL,
    order_id                 TEXT NOT NULL,
    review_score             SMALLINT NOT NULL,
    review_comment_title     TEXT,
    review_comment_message   TEXT,
    review_creation_date     TIMESTAMP NOT NULL,
    review_answer_timestamp  TIMESTAMP NOT NULL,
    review_rank_in_order     INTEGER NOT NULL,
    is_latest_review         BOOLEAN NOT NULL,
    etl_loaded_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (review_id, order_id)
);