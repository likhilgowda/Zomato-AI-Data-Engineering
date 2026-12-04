{{ config(materialized='table') }}

SELECT
    city,
    COUNT(*) AS restaurant_count,
    ROUND(AVG(avg_cost_for_two), 0) AS avg_cost_for_two,
    ROUND(AVG(rating), 2) AS avg_rating,
    SUM(votes) AS total_votes,
    SUM(review_count) AS total_reviews,
    ROUND(100.0 * AVG(CASE WHEN has_online_delivery THEN 1 ELSE 0 END), 1) AS online_delivery_pct,
    ROUND(100.0 * AVG(CASE WHEN has_table_booking THEN 1 ELSE 0 END), 1) AS table_booking_pct
FROM {{ ref('dim_restaurants') }}
GROUP BY city
ORDER BY restaurant_count DESC
