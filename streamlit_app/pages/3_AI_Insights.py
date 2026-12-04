"""Page 3: AI Insights - LLM Sentiment, Themes Word Cloud & Price/Service Perception."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import matplotlib.pyplot as plt
import pandas as pd
import plotly.express as px
import streamlit as st
from wordcloud import WordCloud

from src.ai.llm_enrichment import run_llm_enrichment
from streamlit_app.utils import get_app_settings, load_gold_tables, render_sidebar_status

st.set_page_config(page_title="AI Insights | Zomato AI", page_icon="🤖", layout="wide")
cfg = render_sidebar_status()

st.title("🤖 AI Review Enrichment Insights")
st.caption("Structured GPT-4o-mini insights across sentiment, key themes, price perception, and service quality.")

tables = load_gold_tables()
ai_df = tables["ai_insights"].copy()
dim_rest = tables["dim_restaurants"]

with st.expander("Refresh / Run LLM Enrichment Batch"):
    st.caption("Dashboard loads cached/local AI profiles automatically without making API calls. Use this only to refresh a small sample on demand.")
    mode_choice = st.radio(
        "Enrichment Engine",
        [
            "Local Fast NLP (Instant, 0 API calls)",
            f"Live LLM Sample ({cfg.active_llm_provider.upper()}: {cfg.active_chat_model})",
        ],
        horizontal=True,
        disabled=(cfg.active_llm_provider == "demo"),
    )
    use_local_only = mode_choice.startswith("Local Fast NLP") or cfg.active_llm_provider == "demo"
    max_cap = 5000 if use_local_only else 15
    default_val = 500 if use_local_only else 5
    batch_limit = st.number_input(
        "Restaurants to enrich",
        min_value=1,
        max_value=max_cap,
        value=default_val,
        step=1 if not use_local_only else 100,
    )
    if st.button("Run Enrichment Now"):
        with st.spinner("Enriching restaurant reviews..."):
            try:
                enriched = run_llm_enrichment(
                    limit=int(batch_limit),
                    force_demo=use_local_only,
                    settings=cfg,
                )
                st.cache_data.clear()
                live_cnt = int((enriched["model_used"] != "demo-heuristic-v1").sum())
                if not use_local_only and live_cnt < len(enriched):
                    st.warning(
                        f"Enriched {len(enriched)} restaurants ({live_cnt} via live LLM, "
                        f"{len(enriched) - live_cnt} via local fallback due to rate limits)."
                    )
                else:
                    st.success(f"Enriched {len(enriched)} restaurants successfully!")
                st.rerun()
            except Exception as exc:
                st.error(f"Enrichment failed: {exc}")

if ai_df.empty:
    st.warning("No AI enrichment rows found yet. Click 'Run Enrichment Now' above.")
    st.stop()

# KPIs
pos_pct = 100.0 * (ai_df["sentiment"] == "positive").mean()
avg_score = ai_df["sentiment_score"].mean()
good_srv_pct = 100.0 * (ai_df["service_quality"] == "good").mean()
fair_cheap_pct = 100.0 * ai_df["price_perception"].isin(["cheap", "fair"]).mean()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Enriched Restaurants", f"{len(ai_df):,}")
c2.metric("Positive Sentiment %", f"{pos_pct:.1f}%")
c3.metric("Avg Sentiment Score", f"{avg_score:.2f} / 1.00")
c4.metric("Fair/Cheap Value %", f"{fair_cheap_pct:.1f}%")

st.divider()

col1, col2 = st.columns(2)

with col1:
    st.subheader("Sentiment Distribution")
    sent_counts = ai_df["sentiment"].value_counts().reset_index()
    sent_counts.columns = ["sentiment", "count"]
    fig_sent = px.pie(
        sent_counts,
        names="sentiment",
        values="count",
        hole=0.45,
        color="sentiment",
        color_discrete_map={"positive": "#2E7D32", "mixed": "#F9A825", "negative": "#C62828"},
        height=380,
    )
    st.plotly_chart(fig_sent, use_container_width=True)

with col2:
    st.subheader("Price Perception vs. Actual Price Range")
    merged = ai_df.merge(
        dim_rest[["restaurant_id", "price_range", "avg_cost_for_two"]],
        on="restaurant_id",
        how="left",
    )
    pp_group = (
        merged.groupby(["price_range", "price_perception"], as_index=False)
        .size()
        .rename(columns={"size": "count"})
    )
    fig_pp = px.bar(
        pp_group,
        x="price_range",
        y="count",
        color="price_perception",
        barmode="group",
        color_discrete_map={"cheap": "#1565C0", "fair": "#2E7D32", "expensive": "#E23744"},
        labels={"price_range": "Price Tier (1=Budget, 4=Fine Dining)", "count": "Restaurants"},
        height=380,
    )
    st.plotly_chart(fig_pp, use_container_width=True)

# Themes extraction
theme_counter: Counter[str] = Counter()
for raw in ai_df["key_themes"].dropna():
    try:
        tags = json.loads(str(raw))
        if isinstance(tags, list):
            for t in tags:
                theme_counter[str(t).strip()] += 1
    except Exception:
        for t in str(raw).split(","):
            if t.strip():
                theme_counter[t.strip()] += 1

themes_df = pd.DataFrame(theme_counter.most_common(15), columns=["theme", "mentions"])

col3, col4 = st.columns(2)

with col3:
    st.subheader("Top Extracted Review Themes")
    fig_themes = px.bar(
        themes_df.sort_values("mentions", ascending=True),
        x="mentions",
        y="theme",
        orientation="h",
        color="mentions",
        color_continuous_scale="Reds",
        height=400,
    )
    st.plotly_chart(fig_themes, use_container_width=True)

with col4:
    st.subheader("AI Key Themes Word Cloud")
    if theme_counter:
        wc = WordCloud(width=800, height=420, background_color="#171215", colormap="Reds").generate_from_frequencies(
            dict(theme_counter)
        )
        fig_wc, ax = plt.subplots(figsize=(8, 4.2), facecolor="#171215")
        ax.imshow(wc, interpolation="bilinear")
        ax.axis("off")
        st.pyplot(fig_wc)
    else:
        st.info("No theme tags available for word cloud.")

st.subheader("Service Quality Breakdown by City")
srv_city = (
    ai_df.groupby(["city", "service_quality"], as_index=False)
    .size()
    .rename(columns={"size": "count"})
)
fig_srv = px.bar(
    srv_city,
    x="city",
    y="count",
    color="service_quality",
    barmode="stack",
    color_discrete_map={"good": "#2E7D32", "average": "#F9A825", "poor": "#C62828"},
    height=380,
)
st.plotly_chart(fig_srv, use_container_width=True)
