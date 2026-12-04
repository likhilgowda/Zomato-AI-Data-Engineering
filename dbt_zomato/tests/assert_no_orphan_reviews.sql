-- Fails if any review references a missing restaurant
SELECT
    f.review_id,
    f.restaurant_id
FROM {{ ref('fct_reviews') }} f
LEFT JOIN {{ ref('dim_restaurants') }} d
    ON f.restaurant_id = d.restaurant_id
WHERE d.restaurant_id IS NULL
