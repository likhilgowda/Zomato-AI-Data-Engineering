-- Fails if any restaurant rating falls outside [0, 5]
SELECT
    restaurant_id,
    rating
FROM {{ ref('dim_restaurants') }}
WHERE rating IS NOT NULL
  AND (rating < 0 OR rating > 5)
