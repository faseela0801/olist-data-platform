-- Views for Power BI. Power BI reads ONLY this schema.
-- Rules:
--   * revenue orders = everything except canceled/unavailable
--   * sale orders    = revenue orders that have at least one item
--   * "In window"    = Jan 2017 to Aug 2018, the period with enough orders to
--                      trend reliably (see Phase 5 findings)

CREATE SCHEMA IF NOT EXISTS bi;

-- ---------------------------------------------------------------------
-- Date
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW bi.dim_date AS
SELECT
    date_key,
    full_date,
    calendar_year,
    calendar_quarter,
    calendar_month,
    month_name,
    year_month,
    calendar_year::text || ' Q' || calendar_quarter::text AS year_quarter,
    day_of_month,
    day_of_week,
    day_name,
    week_of_year,
    is_weekend,
    CASE WHEN full_date BETWEEN DATE '2017-01-01' AND DATE '2018-08-31'
         THEN 'In window' ELSE 'Outside window' END AS analysis_window
FROM dw.dim_date;

-- ---------------------------------------------------------------------
-- Product (product_id values are hashes, so we add a readable label)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW bi.dim_product AS
SELECT
    product_key,
    product_id,
    category_name,
    category_name_english,
    category_name_english || ' - ' || left(product_id, 8) AS product_label,
    name_length,
    description_length,
    photos_qty,
    weight_g,
    length_cm,
    height_cm,
    width_cm
FROM dw.dim_product;

-- ---------------------------------------------------------------------
-- Seller and payments: pass-through
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW bi.dim_seller AS
SELECT * FROM dw.dim_seller;

CREATE OR REPLACE VIEW bi.fact_payments AS
SELECT * FROM dw.fact_payments;

-- ---------------------------------------------------------------------
-- Orders: adds sale flag, delivery outcome, review sentiment, and the
-- order number within a customer's history of sale orders.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW bi.fact_orders AS
WITH sale_numbering AS (
    SELECT
        order_id,
        row_number() OVER (PARTITION BY customer_key
                           ORDER BY purchase_timestamp, order_id) AS sale_order_number
    FROM dw.fact_orders
    WHERE is_revenue_order AND has_items
)
SELECT
    o.order_id,
    o.customer_key,
    o.purchase_date_key,
    o.delivered_date_key,
    o.order_status,
    o.purchase_timestamp,
    o.delivered_customer_timestamp,
    o.is_revenue_order,
    o.has_items,
    o.has_payments,
    (o.is_revenue_order AND o.has_items) AS is_sale_order,
    o.delivery_days,
    o.delivery_delay_days,
    o.is_late,
    CASE
        WHEN o.is_late IS NULL THEN 'No delivery date'
        WHEN o.is_late THEN 'Late'
        ELSE 'On time'
    END AS delivery_outcome,
    o.item_count,
    o.items_revenue,
    o.freight_total,
    o.payment_total,
    o.max_installments,
    o.review_count,
    o.review_score,
    CASE
        WHEN o.review_score IS NULL THEN 'No review'
        WHEN o.review_score >= 4 THEN 'Positive (4-5)'
        WHEN o.review_score = 3 THEN 'Neutral (3)'
        ELSE 'Negative (1-2)'
    END AS review_sentiment,
    n.sale_order_number,
    CASE
        WHEN n.sale_order_number IS NULL THEN NULL
        WHEN n.sale_order_number = 1 THEN 'New customer'
        ELSE 'Returning customer'
    END AS order_type
FROM dw.fact_orders o
LEFT JOIN sale_numbering n ON n.order_id = o.order_id;

-- ---------------------------------------------------------------------
-- Order items: inherits order_type so it can be sliced by new/returning
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW bi.fact_order_items AS
SELECT
    i.order_id,
    i.order_item_id,
    i.product_key,
    i.seller_key,
    i.customer_key,
    i.purchase_date_key,
    i.order_status,
    i.is_revenue_order,
    i.price,
    i.freight_value,
    i.line_total,
    o.order_type
FROM dw.fact_order_items i
JOIN bi.fact_orders o ON o.order_id = i.order_id;

-- ---------------------------------------------------------------------
-- Customer: adds lifetime value, order count and the RFM segment (the same
-- logic as query 12). Ties are broken by customer_key so results are
-- reproducible. Reference date = last purchase date in the data.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW bi.dim_customer AS
WITH ref AS (
    SELECT max(purchase_timestamp)::date AS ref_date FROM dw.fact_orders
),
per_customer AS (
    SELECT
        o.customer_key,
        count(*)                        AS lifetime_orders,
        sum(o.items_revenue)            AS lifetime_revenue,
        min(o.purchase_timestamp)::date AS first_purchase_date,
        max(o.purchase_timestamp)::date AS last_purchase_date
    FROM dw.fact_orders o
    WHERE o.is_revenue_order AND o.has_items
    GROUP BY o.customer_key
),
scored AS (
    SELECT
        pc.*,
        (r.ref_date - pc.last_purchase_date) AS recency_days,
        NTILE(4) OVER (ORDER BY (r.ref_date - pc.last_purchase_date) DESC,
                                pc.customer_key) AS r_score,
        NTILE(4) OVER (ORDER BY pc.lifetime_revenue, pc.customer_key) AS m_score
    FROM per_customer pc
    CROSS JOIN ref r
)
SELECT
    c.customer_key,
    c.customer_unique_id,
    c.customer_city,
    c.customer_state,
    c.state_name,
    c.region,
    c.latitude,
    c.longitude,
    COALESCE(s.lifetime_orders, 0)  AS lifetime_orders,
    COALESCE(s.lifetime_revenue, 0) AS lifetime_revenue,
    s.first_purchase_date,
    s.last_purchase_date,
    s.recency_days,
    CASE
        WHEN s.customer_key IS NULL                       THEN 'No qualifying orders'
        WHEN s.lifetime_orders >= 2 AND s.r_score >= 3    THEN 'Loyal repeat buyers'
        WHEN s.lifetime_orders >= 2                       THEN 'Lapsed repeat buyers'
        WHEN s.r_score >= 3 AND s.m_score >= 3            THEN 'Recent high-value one-time'
        WHEN s.r_score >= 3                               THEN 'Recent low-value one-time'
        WHEN s.m_score >= 3                               THEN 'Lapsed high-value one-time'
        ELSE 'Lapsed low-value one-time'
    END AS segment,
    CASE
        WHEN COALESCE(s.lifetime_orders, 0) = 0 THEN 'No orders'
        WHEN s.lifetime_orders = 1              THEN '1 order'
        WHEN s.lifetime_orders = 2              THEN '2 orders'
        ELSE '3+ orders'
    END AS order_count_band
FROM dw.dim_customer c
LEFT JOIN scored s ON s.customer_key = c.customer_key;