{{ config(materialized='view') }}

WITH source AS (
    SELECT *
    FROM {{ source('bronze', 'restaurants_raw') }}
    WHERE TRIM(restaurant_id) IS NOT NULL
),

cleaned AS (
    SELECT
        TRIM(restaurant_id) AS restaurant_id,
        TRIM(REGEXP_REPLACE(name, '\\s+', ' ')) AS name,
        CASE LOWER(TRIM(city))
            WHEN 'bengaluru' THEN 'Bangalore'
            WHEN 'new delhi' THEN 'Delhi'
            WHEN 'bombay' THEN 'Mumbai'
            ELSE INITCAP(TRIM(city))
        END AS city,
        COALESCE(NULLIF(TRIM(locality), ''), 'Unknown') AS locality,
        COALESCE(NULLIF(TRIM(cuisines), ''), 'Multi-Cuisine') AS cuisines,
        SPLIT(COALESCE(NULLIF(TRIM(cuisines), ''), 'Multi-Cuisine'), ',') AS cuisines_array,
        TRIM(SPLIT_PART(COALESCE(NULLIF(TRIM(cuisines), ''), 'Multi-Cuisine'), ',', 1)) AS primary_cuisine,
        CAST(COALESCE(avg_cost_for_two, 500) AS NUMBER(10, 2)) AS avg_cost_for_two,
        CAST(rating AS NUMBER(3, 2)) AS rating,
        CAST(COALESCE(votes, 0) AS NUMBER(12, 0)) AS votes,
        CAST(COALESCE(price_range, 2) AS NUMBER(2, 0)) AS price_range,
        CASE
            WHEN UPPER(TRIM(COALESCE(has_online_delivery, 'No'))) IN ('YES', 'TRUE', '1', 'Y') THEN TRUE
            ELSE FALSE
        END AS has_online_delivery,
        CASE
            WHEN UPPER(TRIM(COALESCE(has_table_booking, 'No'))) IN ('YES', 'TRUE', '1', 'Y') THEN TRUE
            ELSE FALSE
        END AS has_table_booking,
        CAST(latitude AS NUMBER(12, 6)) AS latitude,
        CAST(longitude AS NUMBER(12, 6)) AS longitude,
        ingested_at
    FROM source
    QUALIFY ROW_NUMBER() OVER (PARTITION BY TRIM(restaurant_id) ORDER BY ingested_at DESC) = 1
)

SELECT * FROM cleaned
