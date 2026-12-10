"""Hybrid (Linear α-weighted) and Reciprocal Rank Fusion (RRF, k=60) search operations."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

import core.utils.bm25_utils as bm25_utils
from core.db.operations.search_queries import execute_vector_query
from core.utils.text_properties import normalize_content

DEFAULT_THRESHOLD = 0.25
DEFAULT_TOP_K = 100
DEFAULT_ALPHA = 0.5
DEFAULT_RRF_K = 60


def _run_bm25(query: str, cursor) -> List[Tuple[int, str, float]]:
    bm25_utils.update_bm25_index(cursor, normalize_content)
    if not (bm25_utils.bm25_index and bm25_utils.bm25_corpus):
        return []
    tokens = normalize_content(query).split()
    if not tokens:
        return []
    scores = bm25_utils.bm25_index.get_scores(tokens)
    hits = [
        (doc_id, content, float(scores[i]))
        for i, (doc_id, content) in enumerate(bm25_utils.bm25_corpus)
        if scores[i] > 0
    ]
    hits.sort(key=lambda x: x[2], reverse=True)
    return hits


try:
    TOP_K = int(os.environ.get("TOP_K", "1000"))
except Exception:
    TOP_K = 1000
def search_hybrid(
    query: str,
    conn,
    cursor,
    model,
    top_k: int = DEFAULT_TOP_K,
    threshold: float = DEFAULT_THRESHOLD,
    alpha: float = DEFAULT_ALPHA,
) -> Tuple[List[Tuple[Any, ...]], Dict[str, Any]]:
    """Weighted linear hybrid fusion: alpha * norm(BM25) + (1 - alpha) * cosine."""
    if not query or not query.strip():
        return [], {"sem_results": [], "bm25_results": []}

    sem_results = execute_vector_query(query, conn, cursor, model, top_k, threshold)
    bm25_results = _run_bm25(query, cursor)

    if bm25_results:
        scores = [s for _, _, s in bm25_results]
        min_s, max_s = min(scores), max(scores)
        denom = max_s - min_s if max_s != min_s else 1.0
        bm25_norm = [
            (
                doc_id,
                content,
                (raw_score - min_s) / denom if max_s != min_s else (1.0 if raw_score > 0 else 0.0),
            )
            for doc_id, content, raw_score in bm25_results
        ]
    else:
        bm25_norm = []

    result_map: Dict[int, Dict[str, Any]] = {}
    for r in sem_results:
        doc_id = r[0]
        result_map[doc_id] = {
            "data": r,
            "score": float(r[2]) * (1.0 - alpha),
        }

    for doc_id, content, norm_score in bm25_norm:
        weighted = norm_score * alpha
        if doc_id in result_map:
            result_map[doc_id]["score"] += weighted
        else:
            result_map[doc_id] = {
                "data": (doc_id, content, 0.0, None, None),
                "score": weighted,
            }

    final = sorted(
        (
            (v["data"][0], v["data"][1], float(v["score"]), v["data"][3], v["data"][4])
            for v in result_map.values()
        ),
        key=lambda x: x[2],
        reverse=True,
    )[:top_k]

    return final, {"sem_results": sem_results, "bm25_results": bm25_results}

    scorer = HybridScorer(alpha=ALPHA)
    final, components = scorer.combine(sem_results, bm25_results, top_k=top_k)

def search_rrf(
    query: str,
    conn,
    cursor,
    model,
    top_k: int = DEFAULT_TOP_K,
    threshold: float = DEFAULT_THRESHOLD,
    k: int = DEFAULT_RRF_K,
) -> Tuple[List[Tuple[Any, ...]], Dict[str, Any]]:
    """Reciprocal Rank Fusion: RRF(d) = sum(1 / (k + rank_i(d))) across Semantic + BM25."""
    if not query or not query.strip():
        return [], {"sem_results": [], "bm25_results": []}

    sem_results = execute_vector_query(query, conn, cursor, model, top_k, threshold)
    bm25_results = _run_bm25(query, cursor)[:top_k]

    result_map: Dict[int, Dict[str, Any]] = {}

    for rank, r in enumerate(sem_results, start=1):
        doc_id = r[0]
        result_map[doc_id] = {
            "data": r,
            "score": 1.0 / (k + rank),
        }

    for rank, (doc_id, content, _raw) in enumerate(bm25_results, start=1):
        rrf_contrib = 1.0 / (k + rank)
        if doc_id in result_map:
            result_map[doc_id]["score"] += rrf_contrib
        else:
            result_map[doc_id] = {
                "data": (doc_id, content, 0.0, None, None),
                "score": rrf_contrib,
            }

    final = sorted(
        (
            (v["data"][0], v["data"][1], float(v["score"]), v["data"][3], v["data"][4])
            for v in result_map.values()
        ),
        key=lambda x: x[2],
        reverse=True,
    )[:top_k]

    return final, {"sem_results": sem_results, "bm25_results": bm25_results}
