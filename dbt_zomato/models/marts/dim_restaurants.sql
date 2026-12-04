{{ config(materialized='table') }}

SELECT
    restaurant_id,
    name,
    city,
    locality,
    cuisines,
    cuisines_array,
    primary_cuisine,
    avg_cost_for_two,
    rating,
    votes,
    price_range,
    has_online_delivery,
    has_table_booking,
    latitude,
    longitude,
    avg_review_rating,
    review_count,
    avg_review_length,
    positive_review_count,
    negative_review_count,
    latest_review_date,
    CASE
        WHEN rating >= 4.2 THEN 'Excellent'
        WHEN rating >= 3.7 THEN 'Good'
        WHEN rating >= 3.0 THEN 'Average'
        ELSE 'Needs Improvement'
    END AS rating_tier,
    CASE
        WHEN avg_cost_for_two < 500 THEN 'Budget'
        WHEN avg_cost_for_two < 1100 THEN 'Moderate'
        WHEN avg_cost_for_two < 2000 THEN 'Upscale'
        ELSE 'Fine Dining'
    END AS cost_bucket
FROM {{ ref('int_restaurant_enriched') }}
