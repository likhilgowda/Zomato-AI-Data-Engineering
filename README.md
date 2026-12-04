<div align="center">
  <img src="assets/zomato_logo.jpg" alt="Zomato AI Data Engineering Logo" width="420" />

  # Zomato AI Data Engineering

  **End-to-End Medallion Lakehouse (AWS S3 → Snowflake → dbt → Airflow 2.8) + GenAI Review Enrichment, ChromaDB RAG & Read-Only Text-to-SQL**

  [![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
  [![AWS S3](https://img.shields.io/badge/AWS-S3%20Data%20Lake-FF9900?style=for-the-badge&logo=amazonaws&logoColor=white)](https://aws.amazon.com/s3/)
  [![Snowflake](https://img.shields.io/badge/Snowflake-Medallion%20DW-29B5E8?style=for-the-badge&logo=snowflake&logoColor=white)](https://www.snowflake.com/)
  [![dbt](https://img.shields.io/badge/dbt-Core%20%2B%20Snowflake-FF694B?style=for-the-badge&logo=dbt&logoColor=white)](https://www.getdbt.com/)
  [![Apache Airflow](https://img.shields.io/badge/Airflow-2.8-017CEE?style=for-the-badge&logo=apacheairflow&logoColor=white)](https://airflow.apache.org/)
  [![Streamlit](https://img.shields.io/badge/Streamlit-Zomato%20UI-E23744?style=for-the-badge&logo=streamlit&logoColor=white)](https://streamlit.io/)
</div>

---

## Architecture Overview

<div align="center">
  <img src="assets/architecture_flow.jpg" alt="Zomato AI Data Engineering Architecture Flow" width="100%" />
</div>

### Medallion Pipeline Flow

1. **Ingestion Layer (`AWS S3` → `Snowflake BRONZE`)**
   - Generates or ingests `5,000` restaurants and `20,000` customer reviews (`scripts/generate_sample_data.py`).
   - Uploads CSVs to `s3://<bucket>/raw/restaurants/YYYY/MM/DD/` and `/raw/reviews/YYYY/MM/DD/` via Boto3 (`src/ingestion/upload_to_s3.py`).
   - Loads partitioned data into `ZOMATO_DB.BRONZE.RESTAURANTS_RAW` and `REVIEWS_RAW` using Snowflake `COPY INTO` (`src/ingestion/load_s3_to_snowflake.py`).
2. **Transformation & Testing (`dbt` → `SILVER` & `GOLD`)**
   - **`SILVER` (Views):** `stg_restaurants` (type casting, whitespace trimming, city standardization, cuisine array splitting), `stg_reviews` (text normalization, `TRY_TO_DATE`, rating `1–5` filter), and `int_restaurant_enriched` (joined review aggregates).
   - **`GOLD` (Analytics Tables):** `dim_restaurants`, `fct_reviews`, `mart_top_cuisines` (Top 20 cuisines), and `mart_city_performance` (city-level KPIs & delivery/booking adoption).
   - **Tests (`33` dbt data tests):** `unique`, `not_null`, `accepted_values` (`price_range` 1–4, `rating` 1–5), `relationships`, and custom singular SQL assertions.
3. **Orchestration & Data Quality (`Apache Airflow 2.8` / `GitHub Actions`)**
   - Daily `@daily` DAG (`dags/zomato_daily_pipeline.py`):
     `extract_to_s3 >> load_bronze >> dbt_run >> llm_enrichment >> data_quality_checks`
   - Great Expectations-style SQL assertions (`src/utils/data_quality.py`) fail the pipeline if `GOLD` row count is `0`, null ratings exceed `5%`, or duplicate/out-of-range keys exist.
4. **AI Intelligence Layer (`Groq / OpenAI` + `ChromaDB`)**
   - **LLM Review Enrichment (`src/ai/llm_enrichment.py`):** Extracts structured JSON (`sentiment`, `sentiment_score`, `key_themes`, `summary`, `price_perception`, `service_quality`) per restaurant and merges into `ZOMATO_DB.GOLD.RESTAURANT_AI_INSIGHTS`.
   - **RAG Engine (`src/ai/rag_engine.py`):** Indexes reviews in persistent `ChromaDB` (`./chroma_db`) and answers natural-language dining questions with restaurant citations.
   - **Safe Text-to-SQL (`src/ai/text_to_sql.py`):** Translates analytical questions into validated read-only Snowflake `SELECT` queries (strictly blocking `DELETE`, `UPDATE`, `DROP`, `INSERT`, and stacked statements).
5. **Zomato Dining Intelligence Dashboard (`Streamlit + Plotly`)**
   - **Zero-Key Demo Mode:** Automatically falls back to local `data/raw/*.csv`, a local SQLite Gold mirror, local ChromaDB embeddings, and deterministic NLP enrichment if cloud keys are omitted.
   - **Rate-Limit Resilience:** Zero automatic API calls on page load, with graceful `429` fallback across enrichment, RAG, and Text-to-SQL.

---

## Project Structure

```text
zomato-ai-data-engineering/
├── .github/workflows/
│   └── zomato_daily_pipeline.yml    # Automated daily CI/CD pipeline (02:00 UTC)
├── .streamlit/
│   ├── config.toml                  # Zomato dark-crimson theme
│   └── secrets.toml.example         # Streamlit Community Cloud secrets template
├── assets/
│   ├── zomato_logo.jpg              # Project emblem logo
│   └── architecture_flow.jpg        # End-to-end architecture diagram
├── dags/
│   └── zomato_daily_pipeline.py     # Apache Airflow 2.8 @daily DAG
├── dbt_zomato/
│   ├── dbt_project.yml
│   ├── profiles.yml
│   ├── macros/generate_schema_name.sql
│   ├── models/
│   │   ├── staging/                 # stg_restaurants, stg_reviews, sources & tests
│   │   ├── intermediate/            # int_restaurant_enriched
│   │   └── marts/                   # dim_restaurants, fct_reviews, marts & tests
│   └── tests/                       # Singular SQL quality tests
├── scripts/
│   ├── generate_sample_data.py      # 5,000 restaurants + 20,000 reviews generator
│   └── init_snowflake.py            # Automated Snowflake DDL bootstrapper
├── snowflake/
│   └── setup.sql                    # Warehouse, DB, Medallion schemas & tables
├── src/
│   ├── ingestion/                   # upload_to_s3.py, load_s3_to_snowflake.py
│   ├── ai/                          # llm_enrichment.py, rag_engine.py, text_to_sql.py
│   └── utils/                       # config.py, snowflake_conn.py, data_quality.py
├── streamlit_app/
│   ├── app.py                       # Zomato Dining Intelligence home
│   ├── utils.py                     # Theme, branding & cached Gold loaders
│   └── pages/
│       ├── 1_Overview.py            # KPIs, top cuisines, city performance, ratings
│       ├── 2_Restaurant_Explorer.py # Multi-filter explorer + AI profile detail
│       ├── 3_AI_Insights.py         # Sentiment, price perception & theme word cloud
│       └── 4_Chat_With_Data.py      # RAG Chat & Read-Only Text-to-SQL
├── Dockerfile.airflow               # Custom Airflow 2.8 image with pinned deps
├── docker-compose.yml               # Postgres + Airflow Webserver & Scheduler
├── requirements.txt                 # Streamlit & runtime dependencies
└── requirements-pipeline.txt        # dbt & Airflow pipeline dependencies
```

---

## Quickstart

### 1. Clone & Install
```bash
git clone https://github.com/likhilgowda/Zomato-AI-Data-Engineering.git
cd Zomato-AI-Data-Engineering
python -m venv .venv

# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
pip install -r requirements-pipeline.txt
```

### 2. Configure Environment (`.env`)
```bash
cp .env.example .env
```
Fill in your **AWS**, **Snowflake**, and **Groq / OpenAI** credentials in `.env` (or leave placeholders to run in **Demo Mode**).

### 3. Provision & Run Locally
```bash
# 1. Generate synthetic dataset (5,000 restaurants + 20,000 reviews)
python scripts/generate_sample_data.py

# 2. Provision Snowflake Warehouse, DB, Schemas, Stage & Tables
python scripts/init_snowflake.py

# 3. Upload raw CSVs to S3 & load Snowflake BRONZE
python -m src.ingestion.upload_to_s3
python -m src.ingestion.load_s3_to_snowflake

# 4. Run dbt transformations & all 33 data tests
cd dbt_zomato
dbt build --profiles-dir . --project-dir .
cd ..

# 5. Run LLM review enrichment & build ChromaDB RAG index
python -m src.ai.llm_enrichment --limit 15
python -m src.ai.rag_engine --index --query "What do people say about biryani in Bangalore?"

# 6. Launch Zomato Streamlit Dashboard
streamlit run streamlit_app/app.py
```

### 4. Run with Apache Airflow 2.8 (Docker Compose)
```bash
docker compose up -d --build
# Open Airflow UI at http://localhost:8080 (username: airflow, password: airflow)

# Trigger the daily pipeline manually:
docker compose exec airflow-webserver airflow dags trigger zomato_daily_pipeline
```

---

## Free Cloud Deployment (24/7 Live)

1. **Dashboard on Streamlit Community Cloud (Free):**
   - Deploy `streamlit_app/app.py` on [share.streamlit.io](https://share.streamlit.io/) with **Python `3.11`** selected under **Advanced settings**.
   - Paste your credentials into **App settings → Secrets** using [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example).
2. **Automated Daily Pipeline on GitHub Actions (Free):**
   - Add `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `S3_BUCKET`, `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD`, and `GROQ_API_KEY` under **Repository Settings → Secrets and variables → Actions**.
   - [`.github/workflows/zomato_daily_pipeline.yml`](.github/workflows/zomato_daily_pipeline.yml) executes the full S3 → Snowflake → dbt → Groq → Quality Checks pipeline automatically every day at `02:00 UTC`.
