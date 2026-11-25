-- Rebuild the dw schema from staging. Runs as one transaction (see run_sql.py).
-- Surrogate keys are regenerated on every run; facts and dimensions are
-- rebuilt together, so they always stay consistent.

TRUNCATE
    dw.fact_payments,
    dw.fact_order_items,
    dw.fact_orders,
    dw.dim_customer,
    dw.dim_seller,
    dw.dim_product,
    dw.dim_date
RESTART IDENTITY;

-- ---------------------------------------------------------------------
-- Brazilian states lookup (temporary, dropped at commit)
-- ---------------------------------------------------------------------
CREATE TEMP TABLE tmp_state (
    state_code  VARCHAR(2) PRIMARY KEY,
    state_name  TEXT NOT NULL,
    region      TEXT NOT NULL
) ON COMMIT DROP;

INSERT INTO tmp_state (state_code, state_name, region) VALUES
    ('AC', 'Acre', 'North'),
    ('AL', 'Alagoas', 'Northeast'),
    ('AP', 'Amapa', 'North'),
    ('AM', 'Amazonas', 'North'),
    ('BA', 'Bahia', 'Northeast'),
    ('CE', 'Ceara', 'Northeast'),
    ('DF', 'Federal District', 'Central-West'),
    ('ES', 'Espirito Santo', 'Southeast'),
    ('GO', 'Goias', 'Central-West'),
    ('MA', 'Maranhao', 'Northeast'),
    ('MT', 'Mato Grosso', 'Central-West'),
    ('MS', 'Mato Grosso do Sul', 'Central-West'),
    ('MG', 'Minas Gerais', 'Southeast'),
    ('PA', 'Para', 'North'),
    ('PB', 'Paraiba', 'Northeast'),
    ('PR', 'Parana', 'South'),
    ('PE', 'Pernambuco', 'Northeast'),
    ('PI', 'Piaui', 'Northeast'),
    ('RJ', 'Rio de Janeiro', 'Southeast'),
    ('RN', 'Rio Grande do Norte', 'Northeast'),
    ('RS', 'Rio Grande do Sul', 'South'),
    ('RO', 'Rondonia', 'North'),
    ('RR', 'Roraima', 'North'),
    ('SC', 'Santa Catarina', 'South'),
    ('SP', 'Sao Paulo', 'Southeast'),
    ('SE', 'Sergipe', 'Northeast'),
    ('TO', 'Tocantins', 'North');

-- ---------------------------------------------------------------------
-- dim_date: every day from 2016-01-01 to 2018-12-31 (covers all order dates
-- and estimated delivery dates). Names come from arrays so they never
-- depend on the database locale.
-- ---------------------------------------------------------------------
INSERT INTO dw.dim_date (
    date_key, full_date, calendar_year, calendar_quarter, calendar_month,
    month_name, year_month, day_of_month, day_of_week, day_name,
    week_of_year, is_weekend
)
SELECT
    to_char(g.d, 'YYYYMMDD')::integer,
    g.d::date,
    EXTRACT(YEAR FROM g.d)::smallint,
    EXTRACT(QUARTER FROM g.d)::smallint,
    EXTRACT(MONTH FROM g.d)::smallint,
    (ARRAY['January', 'February', 'March', 'April', 'May', 'June', 'July',
           'August', 'September', 'October', 'November', 'December'])
        [EXTRACT(MONTH FROM g.d)::integer],
    to_char(g.d, 'YYYY-MM'),
    EXTRACT(DAY FROM g.d)::smallint,
    EXTRACT(ISODOW FROM g.d)::smallint,
    (ARRAY['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday',
           'Saturday', 'Sunday'])
        [EXTRACT(ISODOW FROM g.d)::integer],
    EXTRACT(WEEK FROM g.d)::smallint,
    EXTRACT(ISODOW FROM g.d) IN (6, 7)
FROM generate_series('2016-01-01'::timestamp, '2018-12-31'::timestamp,
                     interval '1 day') AS g(d);

-- ---------------------------------------------------------------------
-- dim_customer: one row per person; location from their most recent order.
-- ---------------------------------------------------------------------
INSERT INTO dw.dim_customer (
    customer_unique_id, customer_city, customer_state, state_name, region,
    customer_zip_code_prefix, latitude, longitude
)
SELECT DISTINCT ON (c.customer_unique_id)
    c.customer_unique_id,
    c.customer_city,
    c.customer_state,
    s.state_name,
    s.region,
    c.customer_zip_code_prefix,
    g.geolocation_lat,
    g.geolocation_lng
FROM staging.customers c
LEFT JOIN staging.orders o ON o.customer_id = c.customer_id
LEFT JOIN tmp_state s ON s.state_code = c.customer_state
LEFT JOIN staging.geolocation g
       ON g.geolocation_zip_code_prefix = c.customer_zip_code_prefix
ORDER BY c.customer_unique_id,
         o.order_purchase_timestamp DESC NULLS LAST,
         c.customer_id;

-- ---------------------------------------------------------------------
-- dim_seller
-- ---------------------------------------------------------------------
INSERT INTO dw.dim_seller (
    seller_id, seller_city, seller_state, state_name, region,
    seller_zip_code_prefix, latitude, longitude
)
SELECT
    sl.seller_id,
    sl.seller_city,
    sl.seller_state,
    s.state_name,
    s.region,
    sl.seller_zip_code_prefix,
    g.geolocation_lat,
    g.geolocation_lng
FROM staging.sellers sl
LEFT JOIN tmp_state s ON s.state_code = sl.seller_state
LEFT JOIN staging.geolocation g
       ON g.geolocation_zip_code_prefix = sl.seller_zip_code_prefix;

-- ---------------------------------------------------------------------
-- dim_product
-- ---------------------------------------------------------------------
INSERT INTO dw.dim_product (
    product_id, category_name, category_name_english, name_length,
    description_length, photos_qty, weight_g, length_cm, height_cm, width_cm
)
SELECT
    product_id,
    product_category_name,
    product_category_name_english,
    product_name_length,
    product_description_length,
    product_photos_qty,
    product_weight_g,
    product_length_cm,
    product_height_cm,
    product_width_cm
FROM staging.products;

-- ---------------------------------------------------------------------
-- fact_orders: order-level facts. Child tables are aggregated to one row
-- per order BEFORE joining, so no join can multiply order rows.
-- ---------------------------------------------------------------------
WITH item_agg AS (
    SELECT order_id,
           count(*)           AS item_count,
           sum(price)         AS items_revenue,
           sum(freight_value) AS freight_total
    FROM staging.order_items
    GROUP BY order_id
),
pay_agg AS (
    SELECT order_id,
           count(*)                  AS payment_count,
           sum(payment_value)        AS payment_total,
           max(payment_installments) AS max_installments
    FROM staging.payments
    GROUP BY order_id
),
review_agg AS (
    SELECT order_id,
           count(*) AS review_count,
           max(review_score) FILTER (WHERE is_latest_review) AS review_score
    FROM staging.reviews
    GROUP BY order_id
),
cust AS (
    SELECT c.customer_id, dc.customer_key
    FROM staging.customers c
    JOIN dw.dim_customer dc ON dc.customer_unique_id = c.customer_unique_id
)
INSERT INTO dw.fact_orders (
    order_id, customer_key, purchase_date_key, delivered_date_key,
    estimated_delivery_date_key, order_status, purchase_timestamp,
    delivered_customer_timestamp, is_revenue_order, has_items, has_payments,
    flag_missing_delivery_date, flag_carrier_before_approval,
    flag_delivery_before_carrier, delivery_days, delivery_delay_days, is_late,
    item_count, items_revenue, freight_total, payment_count, payment_total,
    max_installments, review_count, review_score, customer_order_number
)
SELECT
    o.order_id,
    cust.customer_key,
    to_char(o.order_purchase_timestamp, 'YYYYMMDD')::integer,
    to_char(o.order_delivered_customer_date, 'YYYYMMDD')::integer,
    to_char(o.order_estimated_delivery_date, 'YYYYMMDD')::integer,
    o.order_status,
    o.order_purchase_timestamp,
    o.order_delivered_customer_date,
    o.is_revenue_order,
    o.has_items,
    o.has_payments,
    o.flag_missing_delivery_date,
    o.flag_carrier_before_approval,
    o.flag_delivery_before_carrier,
    o.delivery_days,
    o.delivery_delay_days,
    o.is_late,
    COALESCE(ia.item_count, 0),
    COALESCE(ia.items_revenue, 0),
    COALESCE(ia.freight_total, 0),
    COALESCE(pa.payment_count, 0),
    COALESCE(pa.payment_total, 0),
    pa.max_installments,
    COALESCE(ra.review_count, 0),
    ra.review_score,
    CASE WHEN o.is_revenue_order THEN
        row_number() OVER (
            PARTITION BY cust.customer_key, o.is_revenue_order
            ORDER BY o.order_purchase_timestamp, o.order_id)
    END
FROM staging.orders o
JOIN cust ON cust.customer_id = o.customer_id
LEFT JOIN item_agg   ia ON ia.order_id = o.order_id
LEFT JOIN pay_agg    pa ON pa.order_id = o.order_id
LEFT JOIN review_agg ra ON ra.order_id = o.order_id;

-- ---------------------------------------------------------------------
-- fact_order_items
-- ---------------------------------------------------------------------
INSERT INTO dw.fact_order_items (
    order_id, order_item_id, product_key, seller_key, customer_key,
    purchase_date_key, order_status, is_revenue_order,
    price, freight_value, line_total
)
SELECT
    i.order_id,
    i.order_item_id,
    dp.product_key,
    ds.seller_key,
    fo.customer_key,
    fo.purchase_date_key,
    fo.order_status,
    fo.is_revenue_order,
    i.price,
    i.freight_value,
    i.line_total
FROM staging.order_items i
JOIN dw.fact_orders fo ON fo.order_id = i.order_id
JOIN dw.dim_product dp ON dp.product_id = i.product_id
JOIN dw.dim_seller  ds ON ds.seller_id = i.seller_id;

-- ---------------------------------------------------------------------
-- fact_payments
-- ---------------------------------------------------------------------
INSERT INTO dw.fact_payments (
    order_id, payment_sequential, customer_key, purchase_date_key,
    order_status, is_revenue_order, payment_type, payment_installments,
    payment_value, flag_zero_value
)
SELECT
    p.order_id,
    p.payment_sequential,
    fo.customer_key,
    fo.purchase_date_key,
    fo.order_status,
    fo.is_revenue_order,
    p.payment_type,
    p.payment_installments,
    p.payment_value,
    p.flag_zero_value
FROM staging.payments p
JOIN dw.fact_orders fo ON fo.order_id = p.order_id;

-- ---------------------------------------------------------------------
-- Self-checks: any failure raises an error and rolls everything back.
-- Inner joins above could silently drop rows, so counts and totals are
-- compared with staging.
-- ---------------------------------------------------------------------
DO $$
DECLARE
    a NUMERIC;
    b NUMERIC;
BEGIN
    SELECT count(*) INTO a FROM dw.fact_orders;
    SELECT count(*) INTO b FROM staging.orders;
    IF a <> b THEN
        RAISE EXCEPTION USING MESSAGE =
            'fact_orders count mismatch: ' || a::text || ' vs ' || b::text;
    END IF;

    SELECT count(*) INTO a FROM dw.fact_order_items;
    SELECT count(*) INTO b FROM staging.order_items;
    IF a <> b THEN
        RAISE EXCEPTION USING MESSAGE =
            'fact_order_items count mismatch: ' || a::text || ' vs ' || b::text;
    END IF;

    SELECT count(*) INTO a FROM dw.fact_payments;
    SELECT count(*) INTO b FROM staging.payments;
    IF a <> b THEN
        RAISE EXCEPTION USING MESSAGE =
            'fact_payments count mismatch: ' || a::text || ' vs ' || b::text;
    END IF;

    SELECT count(*) INTO a FROM dw.dim_customer;
    SELECT count(DISTINCT customer_unique_id) INTO b FROM staging.customers;
    IF a <> b THEN
        RAISE EXCEPTION USING MESSAGE =
            'dim_customer count mismatch: ' || a::text || ' vs ' || b::text;
    END IF;

    SELECT count(*) INTO a FROM dw.dim_seller;
    SELECT count(*) INTO b FROM staging.sellers;
    IF a <> b THEN
        RAISE EXCEPTION USING MESSAGE =
            'dim_seller count mismatch: ' || a::text || ' vs ' || b::text;
    END IF;

    SELECT count(*) INTO a FROM dw.dim_product;
    SELECT count(*) INTO b FROM staging.products;
    IF a <> b THEN
        RAISE EXCEPTION USING MESSAGE =
            'dim_product count mismatch: ' || a::text || ' vs ' || b::text;
    END IF;

    SELECT sum(price) INTO a FROM dw.fact_order_items;
    SELECT sum(price) INTO b FROM staging.order_items;
    IF a <> b THEN
        RAISE EXCEPTION USING MESSAGE =
            'item price total mismatch: ' || a::text || ' vs ' || b::text;
    END IF;

    SELECT count(*) INTO a FROM dw.dim_customer WHERE region IS NULL;
    IF a <> 0 THEN
        RAISE EXCEPTION USING MESSAGE =
            'dim_customer has rows with no region: ' || a::text;
    END IF;

    SELECT count(*) INTO a FROM dw.dim_seller WHERE region IS NULL;
    IF a <> 0 THEN
        RAISE EXCEPTION USING MESSAGE =
            'dim_seller has rows with no region: ' || a::text;
    END IF;
END $$;