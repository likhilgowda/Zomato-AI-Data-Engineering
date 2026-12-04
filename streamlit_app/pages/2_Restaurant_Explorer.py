"""Page 2: Restaurant Explorer - Multi-filter search + AI enrichment detail view."""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from streamlit_app.utils import load_gold_tables, render_sidebar_status

st.set_page_config(page_title="Restaurant Explorer | Zomato AI", page_icon="🔎", layout="wide")
render_sidebar_status()

st.title("🔎 Restaurant Explorer")
st.caption("Filter across 5,000+ restaurants and inspect customer reviews with AI-generated summaries.")

tables = load_gold_tables()
dim_rest = tables["dim_restaurants"].copy()
fct_rev = tables["fct_reviews"]
ai_df = tables["ai_insights"]

# Sidebar / top filters
with st.container():
    f1, f2, f3, f4, f5 = st.columns([1.2, 1.2, 1, 1, 1.6])
    cities = ["All"] + sorted(dim_rest["city"].dropna().unique().tolist())
    sel_city = f1.selectbox("City", cities)

    all_cuisines = sorted(
        {
            c.strip()
            for row in dim_rest["cuisines"].dropna()
            for c in str(row).split(",")
            if c.strip()
        }
    )
    sel_cuisine = f2.selectbox("Cuisine", ["All"] + all_cuisines)
    sel_price = f3.multiselect("Price Range (1-4)", [1, 2, 3, 4], default=[1, 2, 3, 4])
    min_rating = f4.slider("Min Rating", 1.0, 5.0, 3.0, 0.1)
    search_text = f5.text_input("Search Name or Locality", placeholder="e.g., Indiranagar, Saffron...")

filtered = dim_rest[dim_rest["rating"] >= min_rating]
if sel_city != "All":
    filtered = filtered[filtered["city"] == sel_city]
if sel_cuisine != "All":
    filtered = filtered[filtered["cuisines"].str.contains(sel_cuisine, case=False, na=False)]
if sel_price:
    filtered = filtered[filtered["price_range"].isin(sel_price)]
if search_text.strip():
    q = search_text.strip()
    filtered = filtered[
        filtered["name"].str.contains(q, case=False, na=False)
        | filtered["locality"].str.contains(q, case=False, na=False)
    ]

filtered = filtered.sort_values(["rating", "votes"], ascending=[False, False])

st.markdown(f"**Showing {len(filtered):,} matching restaurants**")

display_cols = [
    "restaurant_id",
    "name",
    "city",
    "locality",
    "primary_cuisine",
    "avg_cost_for_two",
    "rating",
    "votes",
    "price_range",
    "review_count",
]
st.dataframe(filtered[display_cols].head(250), use_container_width=True, hide_index=True, height=340)

st.divider()
st.subheader("Restaurant Detail & AI Profile")

if filtered.empty:
    st.warning("No restaurants match your current filter criteria.")
else:
    options = filtered.head(100).apply(
        lambda r: f"{r['restaurant_id']} — {r['name']} ({r['city']}, {r['rating']}★)",
        axis=1,
    ).tolist()
    chosen_label = st.selectbox("Select a restaurant to inspect", options)
    chosen_id = chosen_label.split(" — ")[0].strip()

    rest_row = filtered[filtered["restaurant_id"] == chosen_id].iloc[0]
    ai_match = ai_df[ai_df["restaurant_id"] == chosen_id]

    left, right = st.columns([1.1, 1.2])
    with left:
        st.markdown(f"### {rest_row['name']}")
        st.write(f"**Location:** {rest_row['locality']}, {rest_row['city']}")
        st.write(f"**Cuisines:** {rest_row['cuisines']}")
        st.write(
            f"**Rating:** {rest_row['rating']} ★ ({int(rest_row['votes']):,} votes) | "
            f"**Cost for Two:** ₹{int(rest_row['avg_cost_for_two']):,} (Tier {int(rest_row['price_range'])})"
        )
        st.write(
            f"**Online Delivery:** {'Yes' if rest_row['has_online_delivery'] else 'No'} | "
            f"**Table Booking:** {'Yes' if rest_row['has_table_booking'] else 'No'}"
        )

    with right:
        st.markdown("### AI Enrichment Summary")
        if not ai_match.empty:
            ai_row = ai_match.iloc[0]
            try:
                themes = json.loads(str(ai_row["key_themes"]))
            except Exception:
                themes = [str(ai_row["key_themes"])]
            st.info(ai_row["summary"])
            m1, m2, m3 = st.columns(3)
            m1.metric("Sentiment", f"{str(ai_row['sentiment']).title()} ({ai_row['sentiment_score']:.2f})")
            m2.metric("Price Perception", str(ai_row["price_perception"]).title())
            m3.metric("Service Quality", str(ai_row["service_quality"]).title())
            st.write("**Key Themes:** " + " · ".join(f"`{t}`" for t in themes))
        else:
            st.warning("AI insight not generated yet for this restaurant.")

    st.markdown("#### Recent Customer Reviews")
    rest_reviews = fct_rev[fct_rev["restaurant_id"] == chosen_id].sort_values(
        "review_date", ascending=False
    )
    for _, rev in rest_reviews.head(5).iterrows():
        st.markdown(
            f"- **{rev['user_name']}** ({rev['rating']}★, {rev['review_date']}): {rev['review_text']}"
        )
