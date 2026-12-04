-- Fails if any restaurant has non-positive avg_cost_for_two
SELECT
    restaurant_id,
    avg_cost_for_two
FROM {{ ref('dim_restaurants') }}
WHERE avg_cost_for_two <= 0
