-- DEV ONLY: empties all staging tables. Never run against real data.
TRUNCATE TABLE
    staging.customers,
    staging.sellers,
    staging.geolocation,
    staging.categories,
    staging.products,
    staging.orders,
    staging.order_items,
    staging.payments,
    staging.reviews;