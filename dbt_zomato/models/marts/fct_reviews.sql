{{ config(materialized='table') }}

SELECT
    rev.review_id,
    rev.restaurant_id,
    rest.name AS restaurant_name,
    rest.city,
    rest.primary_cuisine,
    rest.price_range,
    rev.user_name,
    rev.review_text,
    rev.review_length,
    rev.rating,
    rev.review_date,
    rev.sentiment_hint AS sentiment_label
FROM {{ ref('stg_reviews') }} rev
INNER JOIN {{ ref('dim_restaurants') }} rest
    ON rev.restaurant_id = rest.restaurant_id
