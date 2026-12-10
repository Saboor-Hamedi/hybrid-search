"""Semantic (384-d pgvector cosine) search operation for FastAPI."""

from core.db.operations.search_queries import execute_vector_query

DEFAULT_THRESHOLD = 0.25
DEFAULT_TOP_K = 100


def search_semantic(query: str, conn, cursor, model, top_k: int = DEFAULT_TOP_K, threshold: float = DEFAULT_THRESHOLD):
    if not query or not query.strip():
        return [], {}
    results = execute_vector_query(query, conn, cursor, model, top_k, threshold)
    return results, {}
