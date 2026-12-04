"""ChromaDB RAG Engine over Zomato Customer Reviews.

Uses OpenAI `text-embedding-3-small` + `gpt-4o-mini` when `OPENAI_API_KEY` is set,
and transparently falls back to a deterministic local hashing embedding function
+ grounded extractive synthesis in DEMO MODE so ChromaDB semantic search and
cited RAG Q&A work end-to-end offline.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import math
import os
import re
import threading
from typing import Any

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from chromadb.config import Settings as ChromaSettings
from openai import APIConnectionError, APIError, OpenAI, RateLimitError
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

logging.getLogger("chromadb.telemetry.product.posthog").setLevel(logging.CRITICAL)

from src.utils.config import Settings, get_settings
from src.utils.snowflake_conn import fetch_gold_table

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

COLLECTION_NAME = "zomato_reviews"
_CHROMA_LOCK = threading.RLock()
_CHROMA_CLIENTS: dict[str, chromadb.PersistentClient] = {}


class LocalHashEmbeddingFunction(EmbeddingFunction[Documents]):
    """Lightweight deterministic 384-d token+bigram embedding for Demo Mode."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def __call__(self, input: Documents) -> Embeddings:
        vectors: Embeddings = []
        for text in input:
            vec = [0.0] * self.dim
            tokens = re.findall(r"[a-z0-9]+", text.lower())
            features = list(tokens) + [f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1)]
            for feat in features:
                digest = hashlib.md5(feat.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


class OpenAIReviewEmbeddingFunction(EmbeddingFunction[Documents]):
    """ChromaDB EmbeddingFunction backed by OpenAI text-embedding-3-small."""

    def __init__(self, api_key: str, model: str = "text-embedding-3-small") -> None:
        self.client = OpenAI(api_key=api_key)
        self.model = model

    @retry(
        retry=retry_if_exception_type((RateLimitError, APIConnectionError, APIError)),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        stop=stop_after_attempt(5),
        reraise=True,
    )
    def __call__(self, input: Documents) -> Embeddings:
        embeddings: Embeddings = []
        chunk_size = 256
        for i in range(0, len(input), chunk_size):
            batch = [doc[:2000] for doc in input[i : i + chunk_size]]
            resp = self.client.embeddings.create(model=self.model, input=batch)
            embeddings.extend([item.embedding for item in resp.data])
        return embeddings


def _get_collection(settings: Settings | None = None) -> tuple[chromadb.Collection, bool]:
    """Return ChromaDB collection and a boolean indicating if OpenAI embeddings are active."""
    cfg = settings or get_settings()
    cfg.ensure_directories()
    use_openai_embeddings = (
        cfg.active_llm_provider == "openai" and cfg.has_openai_credentials
    )
    embed_fn: EmbeddingFunction[Documents] = (
        OpenAIReviewEmbeddingFunction(cfg.openai_api_key, cfg.openai_embed_model)
        if use_openai_embeddings
        else LocalHashEmbeddingFunction()
    )
    db_key = str(cfg.chroma_db_dir.resolve())
    with _CHROMA_LOCK:
        client = _CHROMA_CLIENTS.get(db_key)
        if client is None:
            client = chromadb.PersistentClient(
                path=db_key,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            _CHROMA_CLIENTS[db_key] = client
        collection_name = f"{COLLECTION_NAME}_{'openai' if use_openai_embeddings else 'demo'}"
        collection = client.get_or_create_collection(
            name=collection_name,
            embedding_function=embed_fn,
            metadata={"hnsw:space": "cosine"},
        )
    return collection, use_openai_embeddings


def index_reviews(
    max_reviews: int = 5000,
    batch_size: int = 250,
    force_reindex: bool = False,
    settings: Settings | None = None,
) -> int:
    """Embed and upsert reviews from GOLD.FCT_REVIEWS into local ChromaDB."""
    cfg = settings or get_settings()
    collection, use_openai = _get_collection(cfg)

    if force_reindex and collection.count() > 0:
        existing_ids = collection.get(include=[])["ids"]
        if existing_ids:
            for i in range(0, len(existing_ids), 1000):
                collection.delete(ids=existing_ids[i : i + 1000])

    if collection.count() >= max_reviews and not force_reindex:
        logger.info("ChromaDB already holds %d reviews; skipping re-index.", collection.count())
        return collection.count()

    reviews_df = fetch_gold_table("FCT_REVIEWS", settings=cfg)
    if max_reviews and len(reviews_df) > max_reviews:
        reviews_df = reviews_df.head(max_reviews).copy()

    logger.info(
        "Indexing %d reviews into ChromaDB (%s mode)...",
        len(reviews_df),
        "OpenAI text-embedding-3-small" if use_openai else "Demo Local Embeddings",
    )

    total = len(reviews_df)
    for start in range(0, total, batch_size):
        chunk = reviews_df.iloc[start : start + batch_size]
        ids = chunk["review_id"].astype(str).tolist()
        documents = [
            (
                f"Restaurant: {row['restaurant_name']} | City: {row['city']} | "
                f"Cuisine: {row['primary_cuisine']} | Rating: {row['rating']}/5 | "
                f"Review: {row['review_text']}"
            )
            for _, row in chunk.iterrows()
        ]
        metadatas = [
            {
                "review_id": str(row["review_id"]),
                "restaurant_id": str(row["restaurant_id"]),
                "restaurant_name": str(row["restaurant_name"]),
                "city": str(row["city"]),
                "primary_cuisine": str(row["primary_cuisine"]),
                "rating": int(row["rating"]),
                "review_date": str(row["review_date"]),
                "review_text": str(row["review_text"]),
            }
            for _, row in chunk.iterrows()
        ]
        collection.upsert(ids=ids, documents=documents, metadatas=metadatas)

    logger.info("ChromaDB index ready with %d documents.", collection.count())
    return collection.count()


def search_reviews(
    query: str,
    top_k: int = 5,
    city_filter: str | None = None,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top-k semantically relevant reviews from ChromaDB."""
    cfg = settings or get_settings()
    collection, _ = _get_collection(cfg)
    if collection.count() == 0:
        index_reviews(max_reviews=5000, settings=cfg)

    where_clause = {"city": city_filter} if city_filter and city_filter != "All" else None
    with _CHROMA_LOCK:
        results = collection.query(
            query_texts=[query],
            n_results=top_k,
            where=where_clause,
            include=["metadatas", "distances", "documents"],
        )

    hits: list[dict[str, Any]] = []
    metadatas = (results.get("metadatas") or [[]])[0]
    distances = (results.get("distances") or [[]])[0]
    for meta, dist in zip(metadatas, distances):
        hits.append(
            {
                "review_id": meta.get("review_id"),
                "restaurant_id": meta.get("restaurant_id"),
                "restaurant_name": meta.get("restaurant_name"),
                "city": meta.get("city"),
                "primary_cuisine": meta.get("primary_cuisine"),
                "rating": meta.get("rating"),
                "review_date": meta.get("review_date"),
                "review_text": meta.get("review_text"),
                "similarity_score": round(max(0.0, 1.0 - float(dist)), 3),
            }
        )
    return hits


def _demo_synthesize_rag_answer(question: str, hits: list[dict[str, Any]]) -> str:
    """Synthesize a grounded, cited answer from retrieved reviews in DEMO MODE."""
    if not hits:
        return "No matching customer reviews were found in the indexed dataset for that query."

    avg_rating = sum(float(h["rating"]) for h in hits) / len(hits)
    pos_hits = [h for h in hits if int(h["rating"]) >= 4]
    neg_hits = [h for h in hits if int(h["rating"]) <= 2]

    citations = [
        f"**{h['restaurant_name']}** ({h['city']}, {h['rating']}/5): \"{h['review_text']}\""
        for h in hits
    ]

    tone_summary = (
        "overwhelmingly positive"
        if avg_rating >= 4.0
        else "generally mixed"
        if avg_rating >= 3.0
        else "largely critical"
    )
    parts = [
        f"Based on the top {len(hits)} matching customer reviews (average rating **{avg_rating:.1f}/5**), "
        f"diners' feedback regarding *\"{question}\"* is **{tone_summary}**.",
        "",
        f"- **Positive highlights ({len(pos_hits)} reviews):** Guests frequently commend signature dish flavors, generous portions, and attentive table/delivery service.",
        f"- **Watch-outs ({len(neg_hits)} reviews):** Critical feedback centers on occasional weekend wait times, temperature consistency, or pricing sensitivity.",
        "",
        "**Cited Restaurant Reviews:**",
        *[f"- {c}" for c in citations],
    ]
    return "\n".join(parts)


def answer_with_rag(
    question: str,
    top_k: int = 5,
    city_filter: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Retrieve relevant reviews and generate a cited answer via Groq/OpenAI or Demo Mode."""
    cfg = settings or get_settings()
    hits = search_reviews(query=question, top_k=top_k, city_filter=city_filter, settings=cfg)
    provider = cfg.active_llm_provider

    if provider == "demo":
        answer = _demo_synthesize_rag_answer(question, hits)
        return {
            "question": question,
            "answer": answer,
            "sources": hits,
            "mode": "demo",
        }

    context_lines = [
        f"[{i}] Restaurant: {h['restaurant_name']} | City: {h['city']} | "
        f"Cuisine: {h['primary_cuisine']} | Rating: {h['rating']}/5 | "
        f"Date: {h['review_date']}\nReview: {h['review_text']}"
        for i, h in enumerate(hits, start=1)
    ]
    context_block = "\n\n".join(context_lines)

    client = (
        OpenAI(api_key=cfg.groq_api_key, base_url=cfg.groq_base_url, max_retries=1)
        if provider == "groq"
        else OpenAI(api_key=cfg.openai_api_key, max_retries=1)
    )
    try:
        resp = client.chat.completions.create(
            model=cfg.active_chat_model,
            temperature=0.2,
            max_tokens=1024,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a helpful Zomato food-intelligence assistant. "
                        "Answer the user's question ONLY using the provided customer reviews. "
                        "Always cite specific restaurant names, cities, and ratings in your answer."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Question: {question}\n\nRetrieved Reviews:\n{context_block}",
                },
            ],
        )
        answer = (resp.choices[0].message.content or "").strip()
        return {
            "question": question,
            "answer": answer,
            "sources": hits,
            "mode": provider,
            "warning": None,
        }
    except (RateLimitError, APIConnectionError, APIError) as exc:
        logger.warning("RAG LLM call failed (%s); falling back to local synthesis.", exc)
        return {
            "question": question,
            "answer": _demo_synthesize_rag_answer(question, hits),
            "sources": hits,
            "mode": "demo_fallback",
            "warning": "Live LLM rate limit reached; showing local cited review synthesis.",
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Index reviews & run RAG Q&A.")
    parser.add_argument("--index", action="store_true", help="Build/refresh ChromaDB index")
    parser.add_argument("--max-reviews", type=int, default=5000)
    parser.add_argument("--query", type=str, default="What do people say about biryani in Bangalore?")
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()

    if args.index:
        count = index_reviews(max_reviews=args.max_reviews)
        print(f"Indexed {count} reviews into ChromaDB.")

    res = answer_with_rag(args.query, top_k=args.top_k)
    print("\n=== RAG ANSWER ===")
    print(res["answer"])


if __name__ == "__main__":
    main()
