"""Page 1: Executive Overview - KPIs, Top Cuisines, City Performance & Rating Distribution."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import plotly.express as px
import streamlit as st

from streamlit_app.utils import load_gold_tables, render_sidebar_status

st.set_page_config(page_title="Overview | Zomato AI", page_icon="📊", layout="wide")
render_sidebar_status()

st.title("📊 Executive Overview")
st.caption("Gold Layer KPIs across restaurants, cuisines, cities, and customer reviews.")

tables = load_gold_tables()
dim_rest = tables["dim_restaurants"]
fct_rev = tables["fct_reviews"]
top_cuisines = tables["mart_top_cuisines"]
city_perf = tables["mart_city_performance"]

# Top KPIs
k1, k2, k3, k4 = st.columns(4)
k1.metric("Total Restaurants", f"{len(dim_rest):,}")
k2.metric("Average Rating", f"{dim_rest['rating'].mean():.2f} ★")
k3.metric("Total Reviews", f"{len(fct_rev):,}")
k4.metric("Avg Cost for Two", f"₹{dim_rest['avg_cost_for_two'].mean():,.0f}")

st.divider()

col1, col2 = st.columns(2)

with col1:
    st.subheader("Top 20 Cuisines by Average Rating")
    fig_cuisines = px.bar(
        top_cuisines.sort_values("avg_rating", ascending=True),
        x="avg_rating",
        y="cuisine",
        orientation="h",
        color="restaurant_count",
        color_continuous_scale="Reds",
        hover_data=["restaurant_count", "avg_cost_for_two", "total_reviews"],
        labels={"avg_rating": "Avg Rating", "cuisine": "Cuisine", "restaurant_count": "Restaurants"},
        height=520,
    )
    fig_cuisines.update_layout(margin=dict(l=10, r=10, t=20, b=10))
    st.plotly_chart(fig_cuisines, use_container_width=True)

with col2:
    st.subheader("City Performance: Avg Cost vs. Avg Rating")
    fig_city = px.scatter(
        city_perf,
        x="avg_cost_for_two",
        y="avg_rating",
        size="restaurant_count",
        color="city",
        text="city",
        hover_data=["restaurant_count", "online_delivery_pct", "table_booking_pct"],
        labels={"avg_cost_for_two": "Avg Cost for Two (₹)", "avg_rating": "Avg Rating"},
        height=520,
    )
    fig_city.update_traces(textposition="top center")
    fig_city.update_layout(showlegend=False, margin=dict(l=10, r=10, t=20, b=10))
    st.plotly_chart(fig_city, use_container_width=True)

col3, col4 = st.columns(2)

with col3:
    st.subheader("Restaurant Rating Distribution")
    fig_hist = px.histogram(
        dim_rest,
        x="rating",
        nbins=25,
        color_discrete_sequence=["#E23744"],
        labels={"rating": "Rating", "count": "Restaurants"},
        height=380,
    )
    fig_hist.update_layout(margin=dict(l=10, r=10, t=20, b=10))
    st.plotly_chart(fig_hist, use_container_width=True)

with col4:
    st.subheader("City Restaurant Count & Delivery Adoption")
    fig_city_bar = px.bar(
        city_perf.sort_values("restaurant_count", ascending=False),
        x="city",
        y="restaurant_count",
        color="online_delivery_pct",
        color_continuous_scale="YlOrRd",
        hover_data=["avg_rating", "avg_cost_for_two", "table_booking_pct"],
        labels={"city": "City", "restaurant_count": "Restaurants", "online_delivery_pct": "Online Delivery %"},
        height=380,
    )
    fig_city_bar.update_layout(margin=dict(l=10, r=10, t=20, b=10))
    st.plotly_chart(fig_city_bar, use_container_width=True)

with st.expander("View City Performance Mart Table"):
    st.dataframe(city_perf, use_container_width=True, hide_index=True)
