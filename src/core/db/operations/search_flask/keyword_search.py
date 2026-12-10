"""Keyword (BM25 + PostgreSQL FTS) search operation for FastAPI."""

from core.db.operations.keyword_queries import execute_keyword_query


def search_keyword(query: str, cursor, top_k: int = 1000):
    if not query or not query.strip():
        return [], {}
    results, stats = execute_keyword_query(query, cursor, top_k)
    return results, stats or {}
