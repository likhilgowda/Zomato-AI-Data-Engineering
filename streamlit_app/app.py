"""Zomato AI Data Engineering - Streamlit Analytics & AI Platform."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from streamlit_app.utils import ZOMATO_LOGO_SVG, load_gold_tables, render_sidebar_status

st.set_page_config(
    page_title="zomato | Dining Intelligence Platform",
    page_icon="🍽️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .hero-banner {
        background: linear-gradient(120deg, #E23744 0%, #CB202D 55%, #8E141D 100%);
        padding: 2rem 2.2rem;
        border-radius: 16px;
        color: #FFFFFF;
        margin-bottom: 1.6rem;
        box-shadow: 0 10px 28px rgba(226, 55, 68, 0.28);
        border: 1px solid rgba(255, 255, 255, 0.14);
    }
    .hero-brand {
        display: flex;
        align-items: center;
        gap: 14px;
        margin-bottom: 0.5rem;
    }
    .hero-wordmark {
        font-size: 2.35rem;
        font-weight: 900;
        font-style: italic;
        letter-spacing: -1px;
        color: #FFFFFF;
        line-height: 1;
    }
    .hero-pill {
        background: rgba(255, 255, 255, 0.18);
        border: 1px solid rgba(255, 255, 255, 0.35);
        color: #FFFFFF;
        padding: 0.25rem 0.7rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 700;
        letter-spacing: 0.8px;
        text-transform: uppercase;
    }
    .hero-banner p {
        margin: 0.35rem 0 0;
        color: rgba(255, 255, 255, 0.94);
        font-size: 1.02rem;
    }
    .arch-card {
        background: linear-gradient(180deg, #1E171B 0%, #171215 100%);
        color: #FAF6F5;
        border: 1px solid rgba(226, 55, 68, 0.24);
        border-left: 4px solid #E23744;
        padding: 1rem 1.2rem;
        border-radius: 10px;
        margin-bottom: 0.85rem;
    }
    .arch-card code {
        color: #FF8A93;
        background-color: rgba(226, 55, 68, 0.16);
        padding: 0.1rem 0.38rem;
        border-radius: 4px;
    }
    .nav-card {
        background: linear-gradient(180deg, #1E171B 0%, #171215 100%);
        border: 1px solid rgba(226, 55, 68, 0.26);
        border-radius: 12px;
        padding: 1.15rem 1.3rem;
        color: #EFE6E8;
        line-height: 1.7;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

render_sidebar_status()

st.markdown(
    """
    <div class="hero-banner">
        <div class="hero-brand">
            <div style="background:#FFFFFF;width:48px;height:48px;border-radius:13px;display:flex;align-items:center;justify-content:center;flex-shrink:0;">
                <svg width="28" height="28" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                    <path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7z" fill="#E23744"/>
                    <path d="M9.5 6.8v4.2c0 .65.45 1.2 1.05 1.35V16h1.1v-3.65c.6-.15 1.05-.7 1.05-1.35V6.8h-.8v3.1h-.55V6.8h-.75v3.1h-.55V6.8h-.55z" fill="#FFFFFF"/>
                    <path d="M14.6 6.8c-.75 0-1.35.85-1.35 2.15 0 1.05.4 1.85.95 2.1V16h1.05v-9.2h-.65z" fill="#FFFFFF"/>
                </svg>
            </div>
            <span class="hero-wordmark">zomato</span>
            <span class="hero-pill">AI Dining Intelligence</span>
        </div>
        <p>End-to-End Medallion Lakehouse (AWS S3 → Snowflake → dbt → Airflow) powered by AI Review Enrichment, ChromaDB RAG &amp; Text-to-SQL</p>
    </div>
    """,
    unsafe_allow_html=True,
)

tables = load_gold_tables()
dim_rest = tables["dim_restaurants"]
fct_rev = tables["fct_reviews"]
ai_df = tables["ai_insights"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Gold Restaurants", f"{len(dim_rest):,}")
c2.metric("Gold Reviews", f"{len(fct_rev):,}")
c3.metric("Cities Covered", f"{dim_rest['city'].nunique():,}")
c4.metric("AI Enriched Profiles", f"{len(ai_df):,}")

st.divider()

col_left, col_right = st.columns([1.2, 1])

with col_left:
    st.subheader("Medallion Architecture Flow")
    st.markdown(
        """
        <div class="arch-card">
            <strong>1. Ingestion (S3 → Snowflake BRONZE)</strong><br/>
            Partitioned raw CSVs (<code>YYYY/MM/DD</code>) loaded via Boto3 &amp; Snowflake <code>COPY INTO</code>.
        </div>
        <div class="arch-card">
            <strong>2. Transformation (dbt SILVER → GOLD)</strong><br/>
            Cleaned views (<code>stg_restaurants</code>, <code>stg_reviews</code>) and analytics marts
            (<code>dim_restaurants</code>, <code>fct_reviews</code>, <code>mart_top_cuisines</code>, <code>mart_city_performance</code>).
        </div>
        <div class="arch-card">
            <strong>3. AI Intelligence Layer</strong><br/>
            LLM review enrichment, ChromaDB semantic RAG search, and read-only Text-to-SQL analytics.
        </div>
        """,
        unsafe_allow_html=True,
    )

with col_right:
    st.subheader("Explore the Platform")
    st.markdown(
        """
        <div class="nav-card">
            Use the left navigation menu to jump into:<br/>
            • <strong>1 Overview</strong> — Executive KPIs, top cuisines, city performance, and rating distributions.<br/>
            • <strong>2 Restaurant Explorer</strong> — Filter by city, cuisine, price range, rating &amp; inspect AI summaries.<br/>
            • <strong>3 AI Insights</strong> — Sentiment breakdown, extracted themes, word cloud &amp; price perception.<br/>
            • <strong>4 Chat With Data</strong> — Ask natural-language questions via <strong>RAG Chat</strong> or <strong>Text-to-SQL</strong>.
        </div>
        """,
        unsafe_allow_html=True,
    )
