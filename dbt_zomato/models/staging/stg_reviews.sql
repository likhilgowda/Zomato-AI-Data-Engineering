{{ config(materialized='view') }}

WITH source AS (
    SELECT *
    FROM {{ source('bronze', 'reviews_raw') }}
),

cleaned AS (
    SELECT
        TRIM(review_id) AS review_id,
        TRIM(restaurant_id) AS restaurant_id,
        COALESCE(NULLIF(TRIM(user_name), ''), 'Anonymous') AS user_name,
        TRIM(REGEXP_REPLACE(COALESCE(review_text, ''), '\\s+', ' ')) AS review_text,
        LENGTH(TRIM(REGEXP_REPLACE(COALESCE(review_text, ''), '\\s+', ' '))) AS review_length,
        CAST(rating AS NUMBER(2, 0)) AS rating,
        TRY_TO_DATE(TRIM(review_date), 'YYYY-MM-DD') AS review_date,
        LOWER(COALESCE(NULLIF(TRIM(sentiment_hint), ''), 'mixed')) AS sentiment_hint,
        ingested_at
    FROM source
    WHERE TRIM(review_id) IS NOT NULL
      AND TRIM(restaurant_id) IS NOT NULL
      AND CAST(rating AS NUMBER(2, 0)) BETWEEN 1 AND 5
      AND TRY_TO_DATE(TRIM(review_date), 'YYYY-MM-DD') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY TRIM(review_id) ORDER BY ingested_at DESC) = 1
)

SELECT * FROM cleaned
