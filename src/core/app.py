"""FastAPI backend for Hybrid Search (Hybrid Linear, RRF, Semantic, BM25)."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.wsgi import WSGIMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

sys.path.append(os.path.dirname(__file__))
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
sys.path.append(os.path.join(os.path.dirname(__file__), "..", ".."))

from core.db.db_connection import db_connection, get_model
from core.db.operations.search_flask.hybrid_search import search_hybrid, search_rrf
from core.db.operations.search_flask.keyword_search import search_keyword
from core.db.operations.search_flask.semantic_search import search_semantic
from core.utils.text_cleansing import clean_page_content

model = None
MAX_CANDIDATES = 1000


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global model
    model = get_model()
    print("Embedding model loaded" if model else "Warning: embedding model failed to load")
    yield


app = FastAPI(title="Hybrid Search API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8080",
        "http://127.0.0.1:8080",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "tauri://localhost",
        "null",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_embedder():
    global model
    if model is None:
        model = get_model()
    if model is None:
        raise HTTPException(status_code=503, detail="Embedding model failed to load")
    return model


def get_db():
    conn = db_connection()
    if not conn:
        raise HTTPException(status_code=503, detail="Database connection failed")
    return conn, conn.cursor()


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    page: int = Field(1, ge=1)
    page_size: int = Field(10, ge=1, le=200)
    mode: Literal["hybrid", "rrf", "semantic", "keyword"] = "hybrid"
    alpha: float = Field(0.5, ge=0.0, le=1.0)


class CompareRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int = Field(10, ge=1, le=50)
    alpha: float = Field(0.5, ge=0.0, le=1.0)


class SearchResult(BaseModel):
    doc_id: int
    content: str
    score: float
    language: str
    created_at: str
    semantic_score: Optional[float] = None
    bm25_score: Optional[float] = None
    semantic_weight: Optional[float] = None
    bm25_weight: Optional[float] = None
    origin_mode: Optional[str] = None


class SearchResponse(BaseModel):
    results: List[SearchResult]
    stats: dict
    pagination: dict


def _format_rows(rows) -> List[SearchResult]:
    formatted: List[SearchResult] = []
    for r in rows:
        created_at_str = (
            r[4].strftime("%Y-%m-%d")
            if isinstance(r[4], datetime)
            else str(r[4] or "")
        )
        formatted.append(
            SearchResult(
                doc_id=int(r[0]),
                content=str(r[1]),
                score=float(r[2]),
                language=str(r[3] or "unknown"),
                created_at=created_at_str,
            )
        )
    return formatted


@app.get("/health")
def health():
    return {"status": "ok", "model_loaded": model is not None}


@app.get("/documents/count")
def document_count():
    conn, cursor = get_db()
    try:
        cursor.execute("SELECT COUNT(*) FROM document")
        docs = int(cursor.fetchone()[0])
        cursor.execute("SELECT COUNT(*) FROM document_embedding")
        embeddings = int(cursor.fetchone()[0])
        return {"documents": docs, "embeddings": embeddings}
    finally:
        cursor.close()
        conn.close()


@app.post("/search", response_model=SearchResponse)
def search_endpoint(request: SearchRequest):
    start = time.perf_counter()
    conn, cursor = get_db()

    try:
        page = max(1, request.page)
        page_size = min(200, max(1, request.page_size))
        offset = (page - 1) * page_size
        top_k = MAX_CANDIDATES

        if request.mode == "semantic":
            all_results, _ = search_semantic(request.query, conn, cursor, get_embedder(), top_k=top_k)
            sem_count, bm25_count = len(all_results), 0
        elif request.mode == "keyword":
            all_results, _ = search_keyword(request.query, cursor, top_k=top_k * 2)
            sem_count, bm25_count = 0, len(all_results)
        elif request.mode == "rrf":
            all_results, stats = search_rrf(request.query, conn, cursor, get_embedder(), top_k=top_k)
            sem_count = len(stats.get("sem_results") or [])
            bm25_count = len(stats.get("bm25_results") or [])
        else:
            all_results, stats = search_hybrid(
                request.query, conn, cursor, get_embedder(), top_k=top_k, alpha=request.alpha
            )
            sem_count = len(stats.get("sem_results") or [])
            bm25_count = len(stats.get("bm25_results") or [])

        paginated = all_results[offset : offset + page_size]
        total_results = len(all_results)
        total_pages = (total_results + page_size - 1) // page_size
        formatted = _format_rows(paginated)
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

        cursor.execute(
            """
            INSERT INTO search_logs (query, search_type, top_k, results_count, latency_ms)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (request.query, request.mode, page_size, len(paginated), latency_ms),
        )
        conn.commit()

        return SearchResponse(
            results=formatted,
            stats={
                "search_type": request.mode,
                "query_time_ms": latency_ms,
                "total_candidates": total_results,
                "returned": len(paginated),
                "semantic_count": sem_count,
                "bm25_count": bm25_count,
            },
            pagination={
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
                "total_results": total_results,
            },
        )
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Search failed: {str(e)}")
    finally:
        cursor.close()
        conn.close()


@app.post("/compare")
def compare_algorithms(request: CompareRequest):
    """Run all 4 algorithms side-by-side with full thesis stats & 4x4 Jaccard coherency matrix."""
    conn, cursor = get_db()
    try:
        modes = ("hybrid", "rrf", "semantic", "keyword")
        output: Dict[str, dict] = {}
        doc_sets: Dict[str, set] = {}

        for mode in modes:
            t0 = time.perf_counter()
            if mode == "semantic":
                rows, _ = search_semantic(request.query, conn, cursor, get_embedder(), top_k=request.top_k)
            elif mode == "keyword":
                rows, _ = search_keyword(request.query, cursor, top_k=request.top_k)
            elif mode == "rrf":
                rows, _ = search_rrf(request.query, conn, cursor, get_embedder(), top_k=request.top_k)
            else:
                rows, _ = search_hybrid(
                    request.query, conn, cursor, get_embedder(), top_k=request.top_k, alpha=request.alpha
                )
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            formatted = _format_rows(rows[: request.top_k])
            scores = [r.score for r in formatted]
            mean_score = round(sum(scores) / len(scores), 6) if scores else 0.0
            variance = (
                sum((s - mean_score) ** 2 for s in scores) / len(scores) if len(scores) > 1 else 0.0
            )
            doc_sets[mode] = {r.doc_id for r in formatted}
            output[mode] = {
                "latency_ms": latency_ms,
                "count": len(formatted),
                "coverage": len(formatted) > 0,
                "top_score": round(max(scores), 6) if scores else 0.0,
                "mean_score": mean_score,
                "min_score": round(min(scores), 6) if scores else 0.0,
                "std_score": round(variance ** 0.5, 6),
                "results": [r.model_dump() for r in formatted],
            }

        winner = max(modes, key=lambda m: output[m]["top_score"])
        coherency_matrix: Dict[str, Dict[str, float]] = {}
        for m1 in modes:
            coherency_matrix[m1] = {}
            for m2 in modes:
                union = doc_sets[m1] | doc_sets[m2]
                coherency_matrix[m1][m2] = (
                    round(len(doc_sets[m1] & doc_sets[m2]) / len(union), 4) if union else 0.0
                )

        return {
            "query": request.query,
            "top_k": request.top_k,
            "winner": winner,
            "algorithms": output,
            "coherency_matrix": coherency_matrix,
        }
    finally:
        cursor.close()
        conn.close()


class ChatRequest(BaseModel):
    query: str
    mode: Literal["hybrid", "rrf", "semantic", "keyword"] = "hybrid"
    alpha: float = Field(default=0.5, ge=0.0, le=1.0)
    top_k: int = Field(default=10, ge=1, le=50)
    rag: bool = False


@app.get("/questions")
def list_thesis_questions():
    q_path = Path(__file__).resolve().parent / "experiments" / "questions_50.json"
    if not q_path.exists():
        return {"questions": []}
    return {"questions": json.loads(q_path.read_text(encoding="utf-8"))}


@app.post("/chat")
def chat_endpoint(request: ChatRequest):
    """Unified Search + optional RAG chat endpoint. RAG OFF = 100% local PostgreSQL, zero LLM calls."""
    t0 = time.perf_counter()
    conn, cursor = get_db()
    try:
        if request.mode == "semantic":
            rows, _ = search_semantic(request.query, conn, cursor, get_embedder(), top_k=request.top_k)
        elif request.mode == "keyword":
            rows, _ = search_keyword(request.query, cursor, top_k=request.top_k)
        elif request.mode == "rrf":
            rows, _ = search_rrf(request.query, conn, cursor, get_embedder(), top_k=request.top_k)
        else:
            rows, _ = search_hybrid(
                request.query, conn, cursor, get_embedder(), top_k=request.top_k, alpha=request.alpha
            )
        formatted = _format_rows(rows[: request.top_k])
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        sources = [r.model_dump() for r in formatted]
    finally:
        cursor.close()
        conn.close()

    if not request.rag:
        return {
            "query": request.query,
            "mode": request.mode,
            "rag": False,
            "answer": None,
            "latency_ms": latency_ms,
            "sources": sources,
        }

    context_text = "\n\n".join(
        f"[Doc {s['doc_id']} | score={s['score']:.4f}]: {s['content'][:650]}" for s in sources[:8]
    )
    deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    ollama_url = os.getenv("OLLAMA_URL", "").strip()
    answer = None
    rag_engine = "extractive_local"

    if (deepseek_key or openrouter_key) and sources:
        api_url = (
            "https://api.deepseek.com/chat/completions"
            if deepseek_key
            else "https://openrouter.ai/api/v1/chat/completions"
        )
        api_key = deepseek_key or openrouter_key
        model_name = os.getenv("CHAT_MODEL", "deepseek-chat" if deepseek_key else "openrouter/free")
        rag_engine = "deepseek" if deepseek_key else "openrouter"
        try:
            req_body = json.dumps(
                {
                    "model": model_name,
                    "max_tokens": 512,
                    "temperature": 0.2,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Answer strictly using the retrieved PostgreSQL passages. "
                                "Cite sources inline like [Doc 12]. Be clear and concise."
                            ),
                        },
                        {"role": "user", "content": f"Question: {request.query}\n\nRetrieved:\n{context_text}"},
                    ],
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                api_url,
                data=req_body,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                answer = data["choices"][0]["message"]["content"].strip()
        except Exception as exc:
            rag_engine = f"extractive_local (LLM error: {exc})"
    elif ollama_url and sources:
        try:
            req_body = json.dumps(
                {
                    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
                    "prompt": f"Answer strictly using these passages and cite [Doc ID]:\n{context_text}\n\nQuestion: {request.query}",
                    "stream": False,
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{ollama_url.rstrip('/')}/api/generate",
                data=req_body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                answer = json.loads(resp.read().decode("utf-8")).get("response", "").strip()
                rag_engine = "ollama"
        except Exception as exc:
            rag_engine = f"extractive_local (Ollama error: {exc})"

    if not answer:
        if sources:
            bullets = [
                f"- [Doc {s['doc_id']} | score={s['score']:.4f}] {s['content'][:260].strip()}..."
                for s in sources[:3]
            ]
            answer = "Grounded extractive summary from top PostgreSQL matches:\n" + "\n".join(bullets)
        else:
            answer = "No matching passages found in PostgreSQL."

    return {
        "query": request.query,
        "mode": request.mode,
        "rag": True,
        "rag_engine": rag_engine,
        "answer": answer,
        "latency_ms": latency_ms,
        "sources": sources,
    }


# Mount the Flask Hybrid Search UI & arXiv Fetch/Embed routes at `/` so running
# `uvicorn src.core.app:app --host 127.0.0.1 --port 8000 --reload` serves everything on one port.
from core import flask_app as _flask_module

_flask_module.MOUNTED_IN_FASTAPI = True
_INDEX_HTML_PATH = Path(__file__).resolve().parent / "frontend" / "templates" / "index.html"


@app.get("/", include_in_schema=False)
def root_frontend():
    return HTMLResponse(
        content=_INDEX_HTML_PATH.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


app.mount("/", WSGIMiddleware(_flask_module.app))
