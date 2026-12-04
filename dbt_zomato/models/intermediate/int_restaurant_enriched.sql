{{ config(materialized='view') }}

WITH restaurants AS (
    SELECT * FROM {{ ref('stg_restaurants') }}
),

review_stats AS (
    SELECT
        restaurant_id,
        ROUND(AVG(rating), 2) AS avg_review_rating,
        COUNT(*) AS review_count,
        ROUND(AVG(review_length), 1) AS avg_review_length,
        SUM(CASE WHEN rating >= 4 THEN 1 ELSE 0 END) AS positive_review_count,
        SUM(CASE WHEN rating <= 2 THEN 1 ELSE 0 END) AS negative_review_count,
        MAX(review_date) AS latest_review_date
    FROM {{ ref('stg_reviews') }}
    GROUP BY restaurant_id
)

SELECT
    r.restaurant_id,
    r.name,
    r.city,
    r.locality,
    r.cuisines,
    r.cuisines_array,
    r.primary_cuisine,
    r.avg_cost_for_two,
    r.rating,
    r.votes,
    r.price_range,
    r.has_online_delivery,
    r.has_table_booking,
    r.latitude,
    r.longitude,
    rs.avg_review_rating,
    COALESCE(rs.review_count, 0) AS review_count,
    COALESCE(rs.avg_review_length, 0) AS avg_review_length,
    COALESCE(rs.positive_review_count, 0) AS positive_review_count,
    COALESCE(rs.negative_review_count, 0) AS negative_review_count,
    rs.latest_review_date
FROM restaurants r
LEFT JOIN review_stats rs
    ON r.restaurant_id = rs.restaurant_id
