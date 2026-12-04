{{ config(materialized='table') }}

WITH exploded_cuisines AS (
    SELECT
        r.restaurant_id,
        r.rating,
        r.avg_cost_for_two,
        r.votes,
        r.review_count,
        TRIM(f.value::STRING) AS cuisine
    FROM {{ ref('dim_restaurants') }} r,
    LATERAL FLATTEN(input => r.cuisines_array) f
    WHERE TRIM(f.value::STRING) IS NOT NULL
      AND TRIM(f.value::STRING) <> ''
)

SELECT
    cuisine,
    COUNT(DISTINCT restaurant_id) AS restaurant_count,
    ROUND(AVG(rating), 2) AS avg_rating,
    ROUND(AVG(avg_cost_for_two), 0) AS avg_cost_for_two,
    SUM(votes) AS total_votes,
    SUM(review_count) AS total_reviews
FROM exploded_cuisines
GROUP BY cuisine
ORDER BY avg_rating DESC, restaurant_count DESC
LIMIT 20
