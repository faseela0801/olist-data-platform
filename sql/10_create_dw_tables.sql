-- Star schema for the Olist warehouse (schema: dw).
-- Dimensions are created before facts because facts reference them.

CREATE SCHEMA IF NOT EXISTS dw;

-- ---------------------------------------------------------------------
-- Dimensions
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dw.dim_date (
    date_key          INTEGER PRIMARY KEY,          -- yyyymmdd, e.g. 20180131
    full_date         DATE NOT NULL UNIQUE,
    calendar_year     SMALLINT NOT NULL,
    calendar_quarter  SMALLINT NOT NULL,
    calendar_month    SMALLINT NOT NULL,
    month_name        TEXT NOT NULL,
    year_month        TEXT NOT NULL,                -- yyyy-mm, sorts correctly as text
    day_of_month      SMALLINT NOT NULL,
    day_of_week       SMALLINT NOT NULL,            -- 1 = Monday ... 7 = Sunday
    day_name          TEXT NOT NULL,
    week_of_year      SMALLINT NOT NULL,
    is_weekend        BOOLEAN NOT NULL
);

CREATE TABLE IF NOT EXISTS dw.dim_customer (
    customer_key              INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_unique_id        TEXT NOT NULL UNIQUE,  -- one row per real person
    customer_city             TEXT,
    customer_state            VARCHAR(2),
    state_name                TEXT,
    region                    TEXT,
    customer_zip_code_prefix  VARCHAR(5),
    latitude                  DOUBLE PRECISION,
    longitude                 DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS dw.dim_seller (
    seller_key              INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    seller_id               TEXT NOT NULL UNIQUE,
    seller_city             TEXT,
    seller_state            VARCHAR(2),
    state_name              TEXT,
    region                  TEXT,
    seller_zip_code_prefix  VARCHAR(5),
    latitude                DOUBLE PRECISION,
    longitude               DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS dw.dim_product (
    product_key            INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id             TEXT NOT NULL UNIQUE,
    category_name          TEXT NOT NULL,           -- Portuguese, as in the source
    category_name_english  TEXT NOT NULL,
    name_length            INTEGER,
    description_length     INTEGER,
    photos_qty             INTEGER,
    weight_g               DOUBLE PRECISION,
    length_cm              DOUBLE PRECISION,
    height_cm              DOUBLE PRECISION,
    width_cm               DOUBLE PRECISION
);

-- ---------------------------------------------------------------------
-- Facts
-- ---------------------------------------------------------------------

-- Grain: one row per order.
CREATE TABLE IF NOT EXISTS dw.fact_orders (
    order_id                      TEXT PRIMARY KEY,
    customer_key                  INTEGER NOT NULL REFERENCES dw.dim_customer (customer_key),
    purchase_date_key             INTEGER NOT NULL REFERENCES dw.dim_date (date_key),
    delivered_date_key            INTEGER REFERENCES dw.dim_date (date_key),
    estimated_delivery_date_key   INTEGER NOT NULL REFERENCES dw.dim_date (date_key),
    order_status                  TEXT NOT NULL,
    purchase_timestamp            TIMESTAMP NOT NULL,
    delivered_customer_timestamp  TIMESTAMP,
    is_revenue_order              BOOLEAN NOT NULL,
    has_items                     BOOLEAN NOT NULL,
    has_payments                  BOOLEAN NOT NULL,
    flag_missing_delivery_date    BOOLEAN NOT NULL,
    flag_carrier_before_approval  BOOLEAN NOT NULL,
    flag_delivery_before_carrier  BOOLEAN NOT NULL,
    delivery_days                 NUMERIC(10, 2),
    delivery_delay_days           INTEGER,
    is_late                       BOOLEAN,
    item_count                    INTEGER NOT NULL,
    items_revenue                 NUMERIC(12, 2) NOT NULL,
    freight_total                 NUMERIC(12, 2) NOT NULL,
    payment_count                 INTEGER NOT NULL,
    payment_total                 NUMERIC(12, 2) NOT NULL,
    max_installments              INTEGER,
    review_count                  INTEGER NOT NULL,
    review_score                  SMALLINT CHECK (review_score BETWEEN 1 AND 5),
    customer_order_number         INTEGER
);

-- Grain: one row per item within an order.
CREATE TABLE IF NOT EXISTS dw.fact_order_items (
    order_id           TEXT NOT NULL REFERENCES dw.fact_orders (order_id),
    order_item_id      INTEGER NOT NULL,
    product_key        INTEGER NOT NULL REFERENCES dw.dim_product (product_key),
    seller_key         INTEGER NOT NULL REFERENCES dw.dim_seller (seller_key),
    customer_key       INTEGER NOT NULL REFERENCES dw.dim_customer (customer_key),
    purchase_date_key  INTEGER NOT NULL REFERENCES dw.dim_date (date_key),
    order_status       TEXT NOT NULL,
    is_revenue_order   BOOLEAN NOT NULL,
    price              NUMERIC(10, 2) NOT NULL,
    freight_value      NUMERIC(10, 2) NOT NULL,
    line_total         NUMERIC(10, 2) NOT NULL,
    PRIMARY KEY (order_id, order_item_id)
);

-- Grain: one row per payment within an order.
CREATE TABLE IF NOT EXISTS dw.fact_payments (
    order_id              TEXT NOT NULL REFERENCES dw.fact_orders (order_id),
    payment_sequential    INTEGER NOT NULL,
    customer_key          INTEGER NOT NULL REFERENCES dw.dim_customer (customer_key),
    purchase_date_key     INTEGER NOT NULL REFERENCES dw.dim_date (date_key),
    order_status          TEXT NOT NULL,
    is_revenue_order      BOOLEAN NOT NULL,
    payment_type          TEXT NOT NULL,
    payment_installments  INTEGER NOT NULL,
    payment_value         NUMERIC(10, 2) NOT NULL,
    flag_zero_value       BOOLEAN NOT NULL,
    PRIMARY KEY (order_id, payment_sequential)
);

-- ---------------------------------------------------------------------
-- Indexes. PostgreSQL indexes primary keys automatically but NOT foreign keys.
-- ---------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_fact_orders_customer      ON dw.fact_orders (customer_key);
CREATE INDEX IF NOT EXISTS idx_fact_orders_purchase_date ON dw.fact_orders (purchase_date_key);
CREATE INDEX IF NOT EXISTS idx_fact_orders_status        ON dw.fact_orders (order_status);

CREATE INDEX IF NOT EXISTS idx_fact_items_product        ON dw.fact_order_items (product_key);
CREATE INDEX IF NOT EXISTS idx_fact_items_seller         ON dw.fact_order_items (seller_key);
CREATE INDEX IF NOT EXISTS idx_fact_items_customer       ON dw.fact_order_items (customer_key);
CREATE INDEX IF NOT EXISTS idx_fact_items_purchase_date  ON dw.fact_order_items (purchase_date_key);

CREATE INDEX IF NOT EXISTS idx_fact_payments_customer      ON dw.fact_payments (customer_key);
CREATE INDEX IF NOT EXISTS idx_fact_payments_purchase_date ON dw.fact_payments (purchase_date_key);
CREATE INDEX IF NOT EXISTS idx_fact_payments_type          ON dw.fact_payments (payment_type);

CREATE INDEX IF NOT EXISTS idx_dim_customer_state  ON dw.dim_customer (customer_state);
CREATE INDEX IF NOT EXISTS idx_dim_seller_state    ON dw.dim_seller (seller_state);
CREATE INDEX IF NOT EXISTS idx_dim_product_category ON dw.dim_product (category_name_english);