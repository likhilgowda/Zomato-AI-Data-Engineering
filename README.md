# Zomato AI Data Engineering

End-to-end production Data Engineering + Generative AI platform built on the **Medallion Architecture** (`S3 Raw -> Snowflake BRONZE -> SILVER -> GOLD -> Streamlit + AI Layer`), orchestrated by **Apache Airflow 2.8**, transformed by **dbt-core + dbt-snowflake**, enriched with **OpenAI GPT-4o-mini**, and queried via **ChromaDB RAG** (`text-embedding-3-small`) and **Read-Only Text-to-SQL**.

> **Zero-Key Demo Mode:** If AWS, Snowflake, or OpenAI credentials are omitted from `.env`, the entire pipeline and Streamlit dashboard automatically run in **DEMO MODE** using local `data/raw/*.csv`, a local SQLite Gold mirror, local ChromaDB vector embeddings, and deterministic NLP enrichment.

---

## Architecture Diagram

```text
+-----------------------+       +-------------------------+       +----------------------------------+
| Synthetic / Raw CSVs  |       |       AWS S3 Lake       |       |       Snowflake Data Cloud       |
| data/raw/             | ----> | s3://<bucket>/raw/      | ----> | BRONZE (COPY INTO)               |
| - restaurants (5,000) | Boto3 |   restaurants/YYYY/MM/DD|       |  - RESTAURANTS_RAW               |
| - reviews (20,000)    |       |   reviews/YYYY/MM/DD    |       |  - REVIEWS_RAW                   |
+-----------------------+       +-------------------------+       +----------------+-----------------+
                                                                                   |
                                                                              dbt build
                                                                                   v
+---------------------------------------------------------------------------------------------------+
| Snowflake SILVER (Views)                                                                          |
|  - stg_restaurants (trimmed, typed, city standardized, split cuisines)                            |
|  - stg_reviews (whitespace cleaned, dates parsed, rating 1-5 filtered)                            |
|  - int_restaurant_enriched (joined aggregates: avg_review_rating, review_count, review_length)    |
+--------------------------------------------------+------------------------------------------------+
                                                   |
                                                   v
+---------------------------------------------------------------------------------------------------+
| Snowflake GOLD (Analytics-Ready Tables)                                                           |
|  - dim_restaurants | fct_reviews | mart_top_cuisines | mart_city_performance                    |
|  - RESTAURANT_AI_INSIGHTS (populated by GPT-4o-mini batch enrichment)                             |
+-------------------------+---------------------------------------+---------------------------------+
                          |                                       |
         Airflow 2.8 (@daily DAG)                     ChromaDB + OpenAI + Streamlit
   extract_to_s3 -> load_bronze -> dbt_run          - RAG Chat (text-embedding-3-small + GPT-4o-mini)
   -> llm_enrichment -> data_quality_checks         - Read-Only Text-to-SQL + 4-page Dashboard
```

---

## Tech Stack

- **Language:** Python 3.11
- **Data Lake:** AWS S3 (`boto3`)
- **Cloud Warehouse:** Snowflake (`snowflake-connector-python`)
- **Transformations & Tests:** `dbt-core` + `dbt-snowflake`
- **Orchestration:** Apache Airflow 2.8 (`docker-compose.yml` with Postgres, Webserver, Scheduler)
- **AI / LLM / RAG:** OpenAI `gpt-4o-mini` & `text-embedding-3-small`, `chromadb`
- **Data Quality:** Great Expectations-style SQL assertions (`src/utils/data_quality.py`) + dbt schema/singular tests
- **Dashboard:** Streamlit + Plotly + WordCloud

---

## Setup Steps

### 1. Create Virtual Environment & Install Dependencies
```bash
cd zomato-ai-data-engineering
python -m venv .venv

# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
# (Optional, for running dbt CLI locally as well):
pip install -r requirements-pipeline.txt
```

### 2. Configure Environment Variables (`.env`)
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
Populate `.env` with your credentials:
- **AWS:** `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `S3_BUCKET`
- **Snowflake:** `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE=ZOMATO_DB`, `SNOWFLAKE_SCHEMA=GOLD`, `SNOWFLAKE_ROLE`
- **OpenAI:** `OPENAI_API_KEY`

*(Leave placeholders as-is to run immediately in **DEMO MODE**.)*

### 3. Provision Snowflake Infrastructure (Production Mode)
Run `snowflake/setup.sql` in a Snowflake Worksheet (replacing `<AWS_ACCESS_KEY_ID>` and `<AWS_SECRET_ACCESS_KEY>` in the S3 stage or attaching a Storage Integration) to create `ZOMATO_WH`, `ZOMATO_DB`, schemas `BRONZE`/`SILVER`/`GOLD`, and raw/AI target tables.

### 4. Generate Synthetic Dataset (5,000 Restaurants + 20,000 Reviews)
```bash
python scripts/generate_sample_data.py
```

---

## Running End-to-End

### Option A: Local CLI / Demo Mode Execution
```bash
# 1. Stage / Upload raw CSVs to S3 (YYYY/MM/DD)
python -m src.ingestion.upload_to_s3

# 2. Load S3 -> Snowflake BRONZE (or build local Demo Gold warehouse)
python -m src.ingestion.load_s3_to_snowflake

# 3. Run dbt transformations & tests (when Snowflake is configured)
cd dbt_zomato
dbt build --profiles-dir . --project-dir .
cd ..

# 4. Run LLM enrichment (GPT-4o-mini or Demo NLP)
python -m src.ai.llm_enrichment --limit 100

# 5. Build ChromaDB vector index & test RAG
python -m src.ai.rag_engine --index --query "What do people say about biryani in Bangalore?"

# 6. Test Text-to-SQL
python -m src.ai.text_to_sql --question "Show top 10 rated restaurants in Delhi"

# 7. Launch Streamlit Dashboard
streamlit run streamlit_app/app.py
```

### Option B: Apache Airflow 2.8 (Docker Compose)
```bash
docker compose up -d
# Wait ~60s for airflow-init and webserver healthcheck, then open http://localhost:8080 (airflow / airflow)

# Trigger the daily pipeline DAG via CLI:
docker compose exec airflow-webserver airflow dags trigger zomato_daily_pipeline
```

---

## Dashboard Pages & Visual Walkthrough

1. **`1_Overview.py` — Executive Overview:**
   - Top KPI cards: Total Restaurants (`5,000`), Average Rating, Total Reviews (`20,000`), Average Cost for Two.
   - Horizontal bar chart of Top 20 Cuisines colored by restaurant count, scatter plot of City Average Cost vs. Average Rating sized by restaurant volume, rating distribution histogram, and city delivery adoption bar chart.
2. **`2_Restaurant_Explorer.py` — Restaurant Explorer:**
   - Interactive filters for City, Cuisine, Price Range (`1–4`), Minimum Rating, and Name/Locality search.
   - Selecting any restaurant displays its full metadata alongside the GPT-4o-mini AI summary, sentiment score, key themes, price perception, service quality, and top 5 customer reviews.
3. **`3_AI_Insights.py` — AI Review Enrichment Insights:**
   - Sentiment distribution donut chart (`positive` / `mixed` / `negative`), Price Perception vs. Actual Price Tier grouped bars, Top 15 Extracted Themes bar chart, WordCloud of review themes, and city-wise Service Quality stacked bars.
4. **`4_Chat_With_Data.py` — Chat With Data:**
   - **RAG Chat tab:** Semantic search over ChromaDB review embeddings with city filtering and cited restaurant review expanders.
   - **Text-to-SQL tab:** 5 one-click analytical presets, read-only SQL validation (blocks `DELETE`/`UPDATE`/`DROP`/`INSERT`), formatted SQL preview, live query results table, and automatic Plotly chart.
