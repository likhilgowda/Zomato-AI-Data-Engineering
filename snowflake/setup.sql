-- ==============================================================================
-- Zomato AI Data Engineering - Snowflake Medallion Infrastructure Setup
-- Run this script once in Snowflake (Worksheet or SnowSQL) as ACCOUNTADMIN
-- or a role with CREATE DATABASE / WAREHOUSE privileges.
-- ==============================================================================

-- 1. Compute Warehouse
CREATE WAREHOUSE IF NOT EXISTS ZOMATO_WH
    WITH
    WAREHOUSE_SIZE = 'XSMALL'
    AUTO_SUSPEND = 60
    AUTO_RESUME = TRUE
    INITIALLY_SUSPENDED = TRUE
    COMMENT = 'Compute warehouse for Zomato AI Data Engineering pipeline';

USE WAREHOUSE ZOMATO_WH;

-- 2. Database & Medallion Schemas
CREATE DATABASE IF NOT EXISTS ZOMATO_DB
    COMMENT = 'Medallion Lakehouse for Zomato Restaurants, Reviews & AI Insights';

USE DATABASE ZOMATO_DB;

CREATE SCHEMA IF NOT EXISTS BRONZE
    COMMENT = 'Raw ingested landing tables from AWS S3';

CREATE SCHEMA IF NOT EXISTS SILVER
    COMMENT = 'Cleaned, typed, and standardized staging/intermediate views';

CREATE SCHEMA IF NOT EXISTS GOLD
    COMMENT = 'Analytics-ready dimensions, facts, marts, and AI enrichment tables';

-- 3. File Format & External S3 Stage (BRONZE)
USE SCHEMA BRONZE;

CREATE OR REPLACE FILE FORMAT ZOMATO_CSV_FORMAT
    TYPE = 'CSV'
    FIELD_DELIMITER = ','
    SKIP_HEADER = 1
    FIELD_OPTIONALLY_ENCLOSED_BY = '"'
    TRIM_SPACE = TRUE
    EMPTY_FIELD_AS_NULL = TRUE
    NULL_IF = ('NULL', 'null', '')
    ERROR_ON_COLUMN_COUNT_MISMATCH = FALSE;

-- Note: Replace AWS_KEY_ID / AWS_SECRET_KEY or configure a STORAGE_INTEGRATION
-- for production IAM role-based access.
CREATE STAGE IF NOT EXISTS ZOMATO_S3_STAGE
    URL = 's3://zomato-ai-data-lake-755329540298/'
    CREDENTIALS = (
        AWS_KEY_ID = '<AWS_ACCESS_KEY_ID>'
        AWS_SECRET_KEY = '<AWS_SECRET_ACCESS_KEY>'
    )
    FILE_FORMAT = ZOMATO_CSV_FORMAT
    COMMENT = 'External stage pointing to S3 raw bucket';

-- 4. BRONZE Raw Tables
CREATE TABLE IF NOT EXISTS ZOMATO_DB.BRONZE.RESTAURANTS_RAW (
    restaurant_id       VARCHAR(32),
    name                VARCHAR(500),
    city                VARCHAR(120),
    locality            VARCHAR(200),
    cuisines            VARCHAR(500),
    avg_cost_for_two    NUMBER(10, 2),
    rating              NUMBER(4, 2),
    votes               NUMBER(12, 0),
    price_range         NUMBER(4, 0),
    has_online_delivery VARCHAR(16),
    has_table_booking   VARCHAR(16),
    latitude            NUMBER(12, 6),
    longitude           NUMBER(12, 6),
    ingested_at         TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()
);

CREATE TABLE IF NOT EXISTS ZOMATO_DB.BRONZE.REVIEWS_RAW (
    review_id           VARCHAR(32),
    restaurant_id       VARCHAR(32),
    user_name           VARCHAR(120),
    review_text         VARCHAR(4000),
    rating              NUMBER(4, 0),
    review_date         VARCHAR(32),
    sentiment_hint      VARCHAR(32),
    ingested_at         TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()
);

-- 5. GOLD AI Enrichment Target Table
CREATE TABLE IF NOT EXISTS ZOMATO_DB.GOLD.RESTAURANT_AI_INSIGHTS (
    restaurant_id       VARCHAR(32) PRIMARY KEY,
    restaurant_name     VARCHAR(500),
    city                VARCHAR(120),
    sentiment           VARCHAR(32),
    sentiment_score     FLOAT,
    key_themes          VARCHAR(1000),
    summary             VARCHAR(2000),
    price_perception    VARCHAR(32),
    service_quality     VARCHAR(32),
    model_used          VARCHAR(64),
    updated_at          TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()
);
