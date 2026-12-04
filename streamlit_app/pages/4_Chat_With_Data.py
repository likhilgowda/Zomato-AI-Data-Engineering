"""Page 4: Chat With Data - RAG Chat (ChromaDB) + Safe Text-to-SQL."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import plotly.express as px
import streamlit as st

from src.ai.rag_engine import answer_with_rag, index_reviews
from src.ai.text_to_sql import EXAMPLE_QUESTIONS, natural_language_to_sql
from streamlit_app.utils import load_gold_tables, render_sidebar_status

st.set_page_config(page_title="Chat With Data | Zomato AI", page_icon="💬", layout="wide")
cfg = render_sidebar_status()

st.title("💬 Chat With Data")
st.caption("Interact with your Zomato Gold warehouse using Retrieval-Augmented Generation (RAG) or Text-to-SQL.")

tables = load_gold_tables()
cities = ["All"] + sorted(tables["dim_restaurants"]["city"].dropna().unique().tolist())

tab_rag, tab_sql = st.tabs(["🔍 RAG Chat (Reviews)", "🧮 Text-to-SQL (Gold Tables)"])

with tab_rag:
    st.subheader("Ask Questions Over Customer Reviews")
    r_col1, r_col2, r_col3 = st.columns([2.5, 1, 0.8])
    rag_question = r_col1.text_input(
        "Ask about dishes, service, ambiance, or city dining trends",
        value="What do people say about biryani in Bangalore?",
    )
    rag_city = r_col2.selectbox("City Filter", cities, key="rag_city")
    rag_top_k = r_col3.number_input("Top-K Reviews", min_value=2, max_value=15, value=5)

    c_btn1, c_btn2 = st.columns([1, 4])
    if c_btn1.button("Ask RAG Assistant", type="primary"):
        with st.spinner("Searching ChromaDB & generating cited answer..."):
            rag_res = answer_with_rag(
                question=rag_question,
                top_k=int(rag_top_k),
                city_filter=None if rag_city == "All" else rag_city,
                settings=cfg,
            )
        if rag_res.get("warning"):
            st.info(rag_res["warning"])
        st.markdown("### Answer")
        st.markdown(rag_res["answer"])

        st.markdown("### Retrieved Review Citations")
        for hit in rag_res["sources"]:
            with st.expander(
                f"{hit['restaurant_name']} ({hit['city']}) — {hit['rating']}★ | Similarity: {hit['similarity_score']}"
            ):
                st.write(f"**Cuisine:** {hit['primary_cuisine']} | **Date:** {hit['review_date']}")
                st.write(hit["review_text"])

    if c_btn2.button("Rebuild ChromaDB Index (5,000 reviews)"):
        with st.spinner("Indexing reviews into ChromaDB..."):
            cnt = index_reviews(max_reviews=5000, force_reindex=True, settings=cfg)
        st.success(f"ChromaDB indexed {cnt:,} reviews.")

with tab_sql:
    st.subheader("Ask Analytical Questions via Safe Text-to-SQL")
    st.write("**Try an example question:**")
    ex_cols = st.columns(len(EXAMPLE_QUESTIONS))
    if "sql_question_input" not in st.session_state:
        st.session_state["sql_question_input"] = EXAMPLE_QUESTIONS[0]

    for idx, q_text in enumerate(EXAMPLE_QUESTIONS):
        if ex_cols[idx].button(f"Q{idx + 1}", help=q_text):
            st.session_state["sql_question_input"] = q_text

    sql_question = st.text_input(
        "Enter your analytical question",
        key="sql_question_input",
    )

    if st.button("Generate & Run SQL", type="primary"):
        try:
            with st.spinner("Generating read-only SQL and querying Gold warehouse..."):
                res = natural_language_to_sql(sql_question, execute=True, settings=cfg)
            if res.get("warning"):
                st.info(res["warning"])
            st.markdown("**Generated Snowflake SQL (Read-Only Validated):**")
            st.code(res["sql"], language="sql")

            if res["error"]:
                st.error(f"Query execution error: {res['error']}")
            else:
                df = res["dataframe"]
                st.markdown(f"**Returned {len(df):,} rows**")
                st.dataframe(df, use_container_width=True, hide_index=True)

                # Automatic chart when numeric + categorical columns exist
                num_cols = df.select_dtypes(include="number").columns.tolist()
                cat_cols = df.select_dtypes(exclude="number").columns.tolist()
                if not df.empty and num_cols and cat_cols:
                    st.markdown("**Quick Visualization**")
                    x_col = cat_cols[1] if len(cat_cols) > 1 and "id" in cat_cols[0].lower() else cat_cols[0]
                    y_col = "rating" if "rating" in num_cols else ("avg_rating" if "avg_rating" in num_cols else num_cols[0])
                    fig_sql = px.bar(
                        df.head(20),
                        x=x_col,
                        y=y_col,
                        color=y_col,
                        color_continuous_scale="Reds",
                        height=380,
                    )
                    st.plotly_chart(fig_sql, use_container_width=True)
        except Exception as exc:
            st.error(f"Blocked or failed query: {exc}")
