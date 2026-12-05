-- Business analysis queries against the dw star schema.
-- Definitions:
--   revenue  = sum of item price on revenue orders (not canceled/unavailable)
--   order    = revenue order with at least one item
--   customer = a person (customer_key = customer_unique_id) with such an order
-- Run with: python src/run_analysis.py

-- @query 01_total_revenue
-- Headline numbers: the KPI cards of the executive dashboard.
SELECT
    sum(i.price)                    AS total_revenue,
    sum(i.freight_value)            AS total_freight,
    count(DISTINCT i.order_id)      AS orders,
    count(DISTINCT i.customer_key)  AS customers,
    count(*)                        AS items_sold
FROM dw.fact_order_items i
WHERE i.is_revenue_order;

-- @query 02_monthly_revenue
-- Monthly revenue with month-over-month growth. The month spine comes from
-- dim_date so months with no sales still appear and LAG compares real
-- neighbouring months.

WITH months AS (
    SELECT DISTINCT d.year_month
    FROM dw.dim_date d
    WHERE d.full_date BETWEEN (SELECT min(purchase_timestamp)::date FROM dw.fact_orders)
                          AND (SELECT max(purchase_timestamp)::date FROM dw.fact_orders)
),
monthly AS (
    SELECT d.year_month,
           sum(i.price)               AS revenue,
           count(DISTINCT i.order_id) AS orders
    FROM dw.fact_order_items i
    JOIN dw.dim_date d ON d.date_key = i.purchase_date_key
    WHERE i.is_revenue_order
    GROUP BY d.year_month
),
filled AS (
    SELECT m.year_month,
           COALESCE(mo.revenue, 0) AS revenue,
           COALESCE(mo.orders, 0)  AS orders
    FROM months m
    LEFT JOIN monthly mo ON mo.year_month = m.year_month
)
SELECT
    year_month,
    revenue,
    orders,
    CASE
        WHEN orders >= 100
         AND LAG(orders) OVER (ORDER BY year_month) >= 100
        THEN ROUND(
            (revenue - LAG(revenue) OVER (ORDER BY year_month)) * 100.0
            / NULLIF(LAG(revenue) OVER (ORDER BY year_month), 0),
            1
        )
    END AS mom_growth_pct
FROM filled
ORDER BY year_month;


-- @query 03_yoy_growth
-- Year-over-year growth for January to August only: the months present in
-- both 2017 and 2018. The last row is the January-August total.
SELECT
    d.calendar_month,
    COALESCE(d.month_name, 'Jan-Aug total') AS month_label,
    sum(i.price) FILTER (WHERE d.calendar_year = 2017) AS revenue_2017,
    sum(i.price) FILTER (WHERE d.calendar_year = 2018) AS revenue_2018,
    round((sum(i.price) FILTER (WHERE d.calendar_year = 2018)
           - sum(i.price) FILTER (WHERE d.calendar_year = 2017)) * 100.0
          / NULLIF(sum(i.price) FILTER (WHERE d.calendar_year = 2017), 0), 1) AS yoy_growth_pct
FROM dw.fact_order_items i
JOIN dw.dim_date d ON d.date_key = i.purchase_date_key
WHERE i.is_revenue_order
  AND d.calendar_year IN (2017, 2018)
  AND d.calendar_month BETWEEN 1 AND 8
GROUP BY ROLLUP ((d.calendar_month, d.month_name))
ORDER BY d.calendar_month NULLS LAST;

-- @query 04_top_products
SELECT
    p.product_id,
    p.category_name_english AS category,
    count(*)                AS units_sold,
    sum(i.price)            AS revenue,
    round(avg(i.price), 2)  AS avg_price
FROM dw.fact_order_items i
JOIN dw.dim_product p ON p.product_key = i.product_key
WHERE i.is_revenue_order
GROUP BY p.product_key, p.product_id, p.category_name_english
ORDER BY revenue DESC, p.product_id
LIMIT 10;

-- @query 05_top_categories
SELECT
    p.category_name_english AS category,
    count(*)                AS units_sold,
    count(DISTINCT i.order_id) AS orders,
    sum(i.price)            AS revenue,
    round(100.0 * sum(i.price) / sum(sum(i.price)) OVER (), 1) AS revenue_share_pct,
    round(avg(i.price), 2)  AS avg_price
FROM dw.fact_order_items i
JOIN dw.dim_product p ON p.product_key = i.product_key
WHERE i.is_revenue_order
GROUP BY p.category_name_english
ORDER BY revenue DESC
LIMIT 15;

-- @query 06_customer_lifetime_value
-- Realized lifetime value per person: everything they spent in the data.
WITH clv AS (
    SELECT i.customer_key,
           sum(i.price)               AS lifetime_revenue,
           count(DISTINCT i.order_id) AS orders
    FROM dw.fact_order_items i
    WHERE i.is_revenue_order
    GROUP BY i.customer_key
)
SELECT
    count(*)                                    AS customers,
    round(avg(lifetime_revenue), 2)             AS avg_clv,
    round((percentile_cont(0.5) WITHIN GROUP
           (ORDER BY lifetime_revenue::double precision))::numeric, 2) AS median_clv,
    max(lifetime_revenue)                       AS max_clv,
    round(avg(lifetime_revenue) FILTER (WHERE orders = 1), 2) AS avg_clv_one_time,
    round(avg(lifetime_revenue) FILTER (WHERE orders > 1), 2) AS avg_clv_repeat
FROM clv;

-- @query 07_repeat_customer_rate
WITH per_customer AS (
    SELECT o.customer_key, count(*) AS orders
    FROM dw.fact_orders o
    WHERE o.is_revenue_order AND o.has_items
    GROUP BY o.customer_key
)
SELECT
    count(*)                                  AS customers,
    count(*) FILTER (WHERE orders >= 2)       AS repeat_customers,
    round(100.0 * count(*) FILTER (WHERE orders >= 2) / count(*), 2) AS repeat_rate_pct
FROM per_customer;

-- @query 08_average_order_value
-- By purchase year, with an overall row last.
SELECT
    COALESCE(d.calendar_year::text, 'All years') AS period,
    count(*)                                         AS orders,
    round(avg(o.items_revenue), 2)                   AS aov_items_only,
    round(avg(o.items_revenue + o.freight_total), 2) AS aov_with_freight
FROM dw.fact_orders o
JOIN dw.dim_date d ON d.date_key = o.purchase_date_key
WHERE o.is_revenue_order AND o.has_items
GROUP BY ROLLUP (d.calendar_year)
ORDER BY d.calendar_year NULLS LAST;

-- @query 09_regional_performance
SELECT
    c.region,
    c.customer_state AS state,
    c.state_name,
    sum(i.price)                AS revenue,
    count(DISTINCT i.order_id)  AS orders,
    round(sum(i.price) / count(DISTINCT i.order_id), 2) AS avg_order_value,
    round(100.0 * sum(i.price) / sum(sum(i.price)) OVER (), 1) AS revenue_share_pct
FROM dw.fact_order_items i
JOIN dw.dim_customer c ON c.customer_key = i.customer_key
WHERE i.is_revenue_order
GROUP BY c.region, c.customer_state, c.state_name
ORDER BY revenue DESC;

-- @query 10_delivery_performance
-- Delivered orders only, by purchase month, with an overall row last.
SELECT
    COALESCE(d.year_month, 'All months') AS purchase_month,
    count(*)                             AS delivered_orders,
    round(avg(o.delivery_days), 1)       AS avg_delivery_days,
    count(*) FILTER (WHERE o.is_late)    AS late_orders,
    round(100.0 * count(*) FILTER (WHERE o.is_late) / count(*), 1) AS late_pct,
    round(avg(o.delivery_delay_days) FILTER (WHERE o.is_late), 1)  AS avg_days_late
FROM dw.fact_orders o
JOIN dw.dim_date d ON d.date_key = o.purchase_date_key
WHERE o.order_status = 'delivered'
  AND o.delivery_days IS NOT NULL
GROUP BY ROLLUP (d.year_month)
ORDER BY d.year_month NULLS LAST;

-- @query 10b_review_score_by_delivery
-- Does lateness hurt satisfaction?
SELECT
    CASE WHEN o.is_late THEN 'late' ELSE 'on time' END AS delivery_outcome,
    count(*)                                           AS reviewed_orders,
    round(avg(o.review_score), 2)                      AS avg_review_score,
    round(100.0 * count(*) FILTER (WHERE o.review_score <= 2) / count(*), 1) AS low_score_pct
FROM dw.fact_orders o
WHERE o.order_status = 'delivered'
  AND o.is_late IS NOT NULL
  AND o.review_score IS NOT NULL
GROUP BY o.is_late
ORDER BY o.is_late;

-- @query 11_payment_analysis
-- Payment mix on revenue orders. Payment totals do not tie exactly to item
-- revenue (see Phase 2), so read this as mix, not as a revenue figure.
SELECT
    p.payment_type,
    count(*)                           AS payments,
    count(DISTINCT p.order_id)         AS orders,
    sum(p.payment_value)               AS total_value,
    round(100.0 * sum(p.payment_value) / sum(sum(p.payment_value)) OVER (), 1) AS value_share_pct,
    round(avg(p.payment_value), 2)     AS avg_payment,
    round(avg(p.payment_installments), 1) AS avg_installments
FROM dw.fact_payments p
WHERE p.is_revenue_order
GROUP BY p.payment_type
ORDER BY total_value DESC;

-- @query 12_customer_segmentation
-- RFM segmentation. Reference date = last purchase date in the data.
WITH ref AS (
    SELECT max(purchase_timestamp)::date AS ref_date FROM dw.fact_orders
),
per_customer AS (
    SELECT o.customer_key,
           count(*)                       AS frequency,
           sum(o.items_revenue)           AS monetary,
           max(o.purchase_timestamp)::date AS last_purchase
    FROM dw.fact_orders o
    WHERE o.is_revenue_order AND o.has_items
    GROUP BY o.customer_key
),
scored AS (
    SELECT pc.customer_key, pc.frequency, pc.monetary,
           (r.ref_date - pc.last_purchase) AS recency_days,
            NTILE(4) OVER (ORDER BY (r.ref_date - pc.last_purchase) DESC,
                                     pc.customer_key) AS r_score,
            NTILE(4) OVER (ORDER BY pc.monetary, pc.customer_key) AS m_score
    FROM per_customer pc
    CROSS JOIN ref r
),
segmented AS (
    SELECT s.*,
           CASE
               WHEN frequency >= 2 AND r_score >= 3 THEN 'Loyal repeat buyers'
               WHEN frequency >= 2                  THEN 'Lapsed repeat buyers'
               WHEN r_score >= 3 AND m_score >= 3   THEN 'Recent high-value one-time'
               WHEN r_score >= 3                    THEN 'Recent low-value one-time'
               WHEN m_score >= 3                    THEN 'Lapsed high-value one-time'
               ELSE 'Lapsed low-value one-time'
           END AS segment
    FROM scored s
)
SELECT
    segment,
    count(*)                                                    AS customers,
    round(100.0 * count(*) / sum(count(*)) OVER (), 1)          AS customer_share_pct,
    round(sum(monetary), 2)                                     AS total_revenue,
    round(100.0 * sum(monetary) / sum(sum(monetary)) OVER (), 1) AS revenue_share_pct,
    round(avg(monetary), 2)                                     AS avg_revenue,
    round(avg(recency_days), 0)                                 AS avg_recency_days
FROM segmented
GROUP BY segment
ORDER BY total_revenue DESC;