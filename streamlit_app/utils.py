"""Shared Streamlit utilities, Zomato branding/theme, and cached warehouse loaders."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
# Preload chromadb before pyarrow/matplotlib/streamlit threads to prevent Windows C++ DLL collisions
import chromadb  # noqa: F401

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.ai.llm_enrichment import run_llm_enrichment
from src.utils.config import Settings, get_settings
from src.utils.snowflake_conn import fetch_gold_table

ZOMATO_LOGO_SVG = """
<div style="display:flex;align-items:center;gap:12px;padding:0.4rem 0 0.9rem 0;border-bottom:1px solid rgba(226,55,68,0.28);margin-bottom:0.8rem;">
  <div style="background:linear-gradient(135deg,#E23744 0%,#B71C1C 100%);width:44px;height:44px;border-radius:12px;display:flex;align-items:center;justify-content:center;box-shadow:0 4px 14px rgba(226,55,68,0.45);flex-shrink:0;">
    <svg width="26" height="26" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7z" fill="#FFFFFF"/>
      <path d="M9.5 6.8v4.2c0 .65.45 1.2 1.05 1.35V16h1.1v-3.65c.6-.15 1.05-.7 1.05-1.35V6.8h-.8v3.1h-.55V6.8h-.75v3.1h-.55V6.8h-.55z" fill="#E23744"/>
      <path d="M14.6 6.8c-.75 0-1.35.85-1.35 2.15 0 1.05.4 1.85.95 2.1V16h1.05v-9.2h-.65z" fill="#E23744"/>
    </svg>
  </div>
  <div>
    <div style="font-size:1.55rem;font-weight:900;font-style:italic;letter-spacing:-0.6px;color:#FFFFFF;line-height:1.05;">zomato</div>
    <div style="font-size:0.68rem;font-weight:700;letter-spacing:1.4px;color:#FF8A93;text-transform:uppercase;margin-top:2px;">Dining Intelligence</div>
  </div>
</div>
"""

ZOMATO_GLOBAL_CSS = """
<style>
.stApp {
    background: radial-gradient(circle at top right, rgba(226, 55, 68, 0.14), transparent 38%),
                radial-gradient(circle at bottom left, rgba(183, 28, 28, 0.10), transparent 35%),
                #121013;
}
section[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #1B1317 0%, #141013 100%);
    border-right: 1px solid rgba(226, 55, 68, 0.22);
}
div[data-testid="stMetric"] {
    background: linear-gradient(180deg, #1E171B 0%, #171215 100%);
    border: 1px solid rgba(226, 55, 68, 0.28);
    border-top: 3px solid #E23744;
    padding: 0.9rem 1.1rem;
    border-radius: 12px;
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.28);
}
div[data-testid="stMetricLabel"] p {
    color: #D7C7CA !important;
    font-weight: 600;
}
div[data-testid="stMetricValue"] {
    color: #FFFFFF !important;
}
.stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #E23744 0%, #CB202D 100%);
    border: none;
    color: #FFFFFF;
    font-weight: 600;
    border-radius: 8px;
}
.stButton > button[kind="primary"]:hover {
    background: linear-gradient(135deg, #F04854 0%, #E23744 100%);
}
.stTabs [data-baseweb="tab-list"] {
    gap: 8px;
}
.stTabs [data-baseweb="tab"] {
    background-color: #1D171A;
    border-radius: 8px 8px 0 0;
    padding: 8px 16px;
    border: 1px solid rgba(226, 55, 68, 0.2);
}
.stTabs [aria-selected="true"] {
    background-color: #E23744 !important;
    color: #FFFFFF !important;
}
.zomato-sidebar-card {
    background: rgba(226, 55, 68, 0.10);
    border: 1px solid rgba(226, 55, 68, 0.25);
    border-radius: 10px;
    padding: 0.75rem 0.9rem;
    margin-top: 0.6rem;
    font-size: 0.85rem;
    color: #EADFE1;
}
</style>
"""


def get_app_settings() -> Settings:
    return get_settings()


def render_sidebar_status() -> Settings:
    """Apply Zomato theme CSS and render clean Zomato branding in the sidebar."""
    cfg = get_app_settings()
    st.markdown(ZOMATO_GLOBAL_CSS, unsafe_allow_html=True)
    st.sidebar.markdown(ZOMATO_LOGO_SVG, unsafe_allow_html=True)
    st.sidebar.markdown(
        """
        <div class="zomato-sidebar-card">
            <strong style="color:#FF8A93;">Explore Dining Insights</strong><br/>
            Discover top-rated restaurants, city trends, AI sentiment profiles, and review-grounded Q&amp;A across India.
        </div>
        """,
        unsafe_allow_html=True,
    )
    return cfg


@st.cache_data(ttl=300, show_spinner="Loading Zomato Gold analytics...")
def load_gold_tables() -> dict[str, pd.DataFrame]:
    """Load all GOLD layer tables with caching; bootstrap AI insights locally if empty."""
    cfg = get_app_settings()
    dim_restaurants = fetch_gold_table("DIM_RESTAURANTS", settings=cfg)
    fct_reviews = fetch_gold_table("FCT_REVIEWS", settings=cfg)
    mart_top_cuisines = fetch_gold_table("MART_TOP_CUISINES", settings=cfg)
    mart_city_performance = fetch_gold_table("MART_CITY_PERFORMANCE", settings=cfg)
    ai_insights = fetch_gold_table("RESTAURANT_AI_INSIGHTS", settings=cfg)

    if ai_insights.empty:
        # Always bootstrap locally (0 external API calls) so page loads never hit rate limits
        ai_insights = run_llm_enrichment(force_demo=True, settings=cfg)

    return {
        "dim_restaurants": dim_restaurants,
        "fct_reviews": fct_reviews,
        "mart_top_cuisines": mart_top_cuisines,
        "mart_city_performance": mart_city_performance,
        "ai_insights": ai_insights,
    }
