"""Fast Flask Search Dashboard for Hybrid Search (Professor Demo & Thesis Showcase).

Supports all 4 algorithms (Hybrid Linear, RRF k=60, Semantic MiniLM-L12-v2, Keyword BM25),
up to 1,000 results per page, full document inspection, and live 4-Algorithm Comparison
with Jaccard Coherency Matrix.

Uses FastAPI at http://127.0.0.1:8000 if running, or automatically queries PostgreSQL +
cached offline paraphrase-multilingual-MiniLM-L12-v2 directly in-process.
"""

from __future__ import annotations

import html
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import requests
from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request, stream_with_context

CORE_DIR = Path(__file__).resolve().parent
SRC_DIR = CORE_DIR.parent
REPO_ROOT = SRC_DIR.parent
for p in (str(REPO_ROOT), str(SRC_DIR), str(CORE_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

load_dotenv(SRC_DIR / ".env")
load_dotenv(REPO_ROOT / ".env")

FASTAPI_URL = os.getenv("FASTAPI_URL", "http://127.0.0.1:8000").rstrip("/")
MODEL_NAME = os.getenv("EMBEDDER_MODEL") or "paraphrase-multilingual-MiniLM-L12-v2"
MOUNTED_IN_FASTAPI = False

app = Flask(
    __name__,
    template_folder=str(CORE_DIR / "frontend" / "templates"),
)


def highlight_terms(text: str, query: str) -> str:
    escaped = html.escape(text or "")
    terms = [t for t in re.split(r"\s+", (query or "").strip()) if len(t) > 1]
    if not terms:
        return escaped
    pattern = re.compile("(" + "|".join(re.escape(t) for t in terms) + ")", re.IGNORECASE)
    return pattern.sub(r"<mark>\1</mark>", escaped)


def _format_rows(rows) -> List[Dict[str, Any]]:
    out = []
    for r in rows:
        out.append(
            {
                "doc_id": int(r[0]),
                "content": str(r[1] or ""),
                "score": float(r[2]),
                "language": str(r[3] or "unknown"),
                "created_at": str(r[4] or ""),
            }
        )
    return out


def _direct_search(query: str, mode: str, alpha: float, page: int, page_size: int) -> Dict[str, Any]:
    from core.db.db_connection import db_connection, get_model
    from core.db.operations.search_flask.hybrid_search import search_hybrid, search_rrf
    from core.db.operations.search_flask.keyword_search import search_keyword
    from core.db.operations.search_flask.semantic_search import search_semantic

    t0 = time.perf_counter()
    conn = db_connection()
    if not conn:
        raise RuntimeError("Could not connect to PostgreSQL. Check src/.env.")
    cursor = conn.cursor()
    try:
        top_k = max(1000, page * page_size)
        if mode == "semantic":
            all_rows, _ = search_semantic(query, conn, cursor, get_model(), top_k=top_k)
            sem_count, bm25_count = len(all_rows), 0
        elif mode == "keyword":
            all_rows, _ = search_keyword(query, cursor, top_k=top_k)
            sem_count, bm25_count = 0, len(all_rows)
        elif mode == "rrf":
            all_rows, st = search_rrf(query, conn, cursor, get_model(), top_k=top_k)
            sem_count = len(st.get("sem_results") or [])
            bm25_count = len(st.get("bm25_results") or [])
        else:
            all_rows, st = search_hybrid(query, conn, cursor, get_model(), top_k=top_k, alpha=alpha)
            sem_count = len(st.get("sem_results") or [])
            bm25_count = len(st.get("bm25_results") or [])

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        total_results = len(all_rows)
        offset = (page - 1) * page_size
        paginated = _format_rows(all_rows[offset : offset + page_size])
        total_pages = max(1, (total_results + page_size - 1) // page_size) if total_results else 0

        return {
            "results": paginated,
            "stats": {
                "query_time_ms": latency_ms,
                "total_candidates": total_results,
                "returned": len(paginated),
                "semantic_count": sem_count,
                "bm25_count": bm25_count,
            },
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
                "total_results": total_results,
            },
        }
    finally:
        cursor.close()
        conn.close()


def _direct_compare(query: str, alpha: float, top_k: int = 20) -> Dict[str, Any]:
    from core.db.db_connection import db_connection, get_model
    from core.db.operations.search_flask.hybrid_search import search_hybrid, search_rrf
    from core.db.operations.search_flask.keyword_search import search_keyword
    from core.db.operations.search_flask.semantic_search import search_semantic

    conn = db_connection()
    if not conn:
        raise RuntimeError("Could not connect to PostgreSQL.")
    cursor = conn.cursor()
    try:
        modes = ("hybrid", "rrf", "semantic", "keyword")
        model = get_model()
        output: Dict[str, dict] = {}
        doc_sets: Dict[str, set] = {}
        for m in modes:
            t0 = time.perf_counter()
            if m == "semantic":
                rows, _ = search_semantic(query, conn, cursor, model, top_k=top_k)
            elif m == "keyword":
                rows, _ = search_keyword(query, cursor, top_k=top_k)
            elif m == "rrf":
                rows, _ = search_rrf(query, conn, cursor, model, top_k=top_k)
            else:
                rows, _ = search_hybrid(query, conn, cursor, model, top_k=top_k, alpha=alpha)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            fmt = _format_rows(rows[:top_k])
            scores = [r["score"] for r in fmt]
            mean_s = round(sum(scores) / len(scores), 4) if scores else 0.0
            var_s = sum((s - mean_s) ** 2 for s in scores) / len(scores) if len(scores) > 1 else 0.0
            doc_sets[m] = {r["doc_id"] for r in fmt}
            output[m] = {
                "latency_ms": latency_ms,
                "count": len(fmt),
                "coverage": len(fmt) > 0,
                "top_score": round(max(scores), 4) if scores else 0.0,
                "mean_score": mean_s,
                "std_score": round(var_s ** 0.5, 4),
            }
        winner = max(modes, key=lambda m: output[m]["top_score"])
        coherency = {
            m1: {
                m2: round(len(doc_sets[m1] & doc_sets[m2]) / len(doc_sets[m1] | doc_sets[m2]), 4)
                if (doc_sets[m1] | doc_sets[m2])
                else 0.0
                for m2 in modes
            }
            for m1 in modes
        }
        return {"winner": winner, "algorithms": output, "coherency_matrix": coherency}
    finally:
        cursor.close()
        conn.close()


def _ai_judge_explain(query: str, results: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], str]:
    """Score each passage and produce an overall AI Judge commentary explaining why it matches or is close."""
    if not results:
        return results, "AI Judge: No matching passages were retrieved for this query."

    q_terms = {t.lower() for t in re.findall(r"[A-Za-z0-9\u0600-\u06FF]{3,}", query)}
    rel_docs: List[str] = []

    for r in results:
        sc = float(r.get("score", 0.0))
        content_low = str(r.get("content", "")).lower()
        matched_terms = sorted([t for t in q_terms if t in content_low])[:5]
        is_rel = 1 if sc >= 0.50 else 0
        r["ai_relevant"] = is_rel
        r["ai_score"] = round(min(1.0, max(0.0, sc)), 4)

        if is_rel:
            rel_docs.append(f"Doc {r['doc_id']} ({sc:.3f})")
            if matched_terms:
                r["ai_reason"] = f"Strong match (score {sc:.3f}): shares key concepts ({', '.join(matched_terms)}) with the query."
            else:
                r["ai_reason"] = f"Strong semantic match (score {sc:.3f}): closely aligned in meaning via dense vector similarity."
        elif sc >= 0.35:
            if matched_terms:
                r["ai_reason"] = f"Close partial match (score {sc:.3f}): mentions {', '.join(matched_terms)} but covers the topic partially."
            else:
                r["ai_reason"] = f"Close semantic neighbor (score {sc:.3f}): contextually related though not a direct answer."
        else:
            r["ai_reason"] = f"Weak match (score {sc:.3f}): low lexical and semantic overlap with the query."

    top = results[0]
    top_sc = float(top.get("score", 0.0))
    summary = (
        f"AI Judge Verdict: {len(rel_docs)} of {len(results)} retrieved passages meet the relevance threshold (>= 0.50). "
        f"Top match is Doc {top['doc_id']} (score {top_sc:.4f}) — {top.get('ai_reason', '')}"
        if rel_docs
        else (
            f"AI Judge Verdict: Closest candidate is Doc {top['doc_id']} (score {top_sc:.4f}). "
            f"None exceeded the 0.50 strict relevance threshold, indicating a partial or paraphrased semantic match."
        )
    )

    # Optional LLM-generated commentary if an API key is configured
    deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if deepseek_key or openrouter_key:
        try:
            api_url = (
                "https://api.deepseek.com/chat/completions"
                if deepseek_key
                else "https://openrouter.ai/api/v1/chat/completions"
            )
            api_key = deepseek_key or openrouter_key
            model_name = os.getenv("JUDGE_MODEL", "deepseek-chat" if deepseek_key else "openrouter/free")
            snippets = "\n".join(
                f"Doc {r['doc_id']} (score={float(r['score']):.3f}): {str(r['content'])[:220]}"
                for r in results[:5]
            )
            llm_resp = requests.post(
                api_url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model_name,
                    "max_tokens": 180,
                    "temperature": 0.2,
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are an Information Retrieval AI Judge. In 2-3 concise sentences, explain why the top retrieved passages match or are close to the user's query, citing Doc IDs and scores.",
                        },
                        {"role": "user", "content": f"Query: {query}\n\nRetrieved:\n{snippets}"},
                    ],
                },
                timeout=20,
            )
            llm_resp.raise_for_status()
            llm_text = llm_resp.json()["choices"][0]["message"]["content"].strip()
            if llm_text:
                summary = llm_text
        except Exception:
            pass

    return results, summary


@app.route("/api/chat/stream", methods=["POST"])
def api_chat_stream():
    """Stream grounded RAG answer tokens live (SSE) after retrieval."""
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query", "")).strip()
    sources = payload.get("sources") or []

    def generate():
        import json as _json

        if not sources:
            yield f"data: {_json.dumps({'token': 'No matching passages found in PostgreSQL.'})}\n\n"
            yield "data: [DONE]\n\n"
            return

        context_text = "\n\n".join(
            f"[Doc {s.get('doc_id')} | score={float(s.get('score', 0)):.4f}]: {str(s.get('content', ''))[:600]}"
            for s in sources[:8]
        )
        deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()

        if deepseek_key or openrouter_key:
            api_url = (
                "https://api.deepseek.com/chat/completions"
                if deepseek_key
                else "https://openrouter.ai/api/v1/chat/completions"
            )
            api_key = deepseek_key or openrouter_key
            model_name = os.getenv("CHAT_MODEL", "deepseek-chat" if deepseek_key else "openrouter/free")
            try:
                with requests.post(
                    api_url,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": model_name,
                        "max_tokens": 512,
                        "temperature": 0.2,
                        "stream": True,
                        "messages": [
                            {
                                "role": "system",
                                "content": "Answer strictly using the retrieved PostgreSQL passages. Cite sources inline like [Doc 12]. Be clear and concise.",
                            },
                            {"role": "user", "content": f"Question: {query}\n\nRetrieved Passages:\n{context_text}"},
                        ],
                    },
                    stream=True,
                    timeout=40,
                ) as resp:
                    resp.raise_for_status()
                    for raw_line in resp.iter_lines(decode_unicode=True):
                        if not raw_line or not raw_line.startswith("data:"):
                            continue
                        chunk_str = raw_line[5:].strip()
                        if chunk_str == "[DONE]":
                            break
                        try:
                            chunk = _json.loads(chunk_str)
                            delta = chunk.get("choices", [{}])[0].get("delta", {}).get("content", "")
                            if delta:
                                yield f"data: {_json.dumps({'token': delta})}\n\n"
                        except Exception:
                            continue
                yield "data: [DONE]\n\n"
                return
            except Exception as exc:
                yield f"data: {_json.dumps({'token': f'(Live LLM unavailable: {exc}) '})}\n\n"

        # Offline live-streamed extractive synthesis from top retrieved passages
        top_lines = [
            f"Based on the retrieved PostgreSQL passages for \"{query}\":\n"
        ] + [
            f"• [Doc {s.get('doc_id')} | {float(s.get('score', 0)):.3f}] {str(s.get('content', '')).strip()[:220]}...\n"
            for s in sources[:3]
        ]
        full_text = "".join(top_lines)
        for word in full_text.split(" "):
            yield f"data: {_json.dumps({'token': word + ' '})}\n\n"
            time.sleep(0.015)
        yield "data: [DONE]\n\n"

    return Response(stream_with_context(generate()), mimetype="text/event-stream")


@app.route("/api/chat", methods=["POST"])
def api_chat():
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query", "")).strip()
    mode = str(payload.get("mode", "hybrid")).strip().lower()
    if mode not in ("hybrid", "rrf", "semantic", "keyword"):
        mode = "hybrid"
    alpha = max(0.0, min(1.0, float(payload.get("alpha", 0.5))))
    top_k = min(10, max(1, int(payload.get("top_k", 5))))
    use_rag = bool(payload.get("rag", False))
    judge_mode = str(payload.get("judge_mode", "human")).strip().lower()

    if not query:
        return jsonify({"error": "Query is required"}), 400

    try:
        if MOUNTED_IN_FASTAPI:
            from core.app import ChatRequest, chat_endpoint

            data = chat_endpoint(
                ChatRequest(query=query, mode=mode, alpha=alpha, top_k=top_k, rag=use_rag)
            )
            results = data.get("sources", [])
            latency_ms = float(data.get("latency_ms", 0.0))
            answer = data.get("answer")
        else:
            try:
                resp = requests.post(
                    f"{FASTAPI_URL}/chat",
                    json={"query": query, "mode": mode, "alpha": alpha, "top_k": top_k, "rag": use_rag},
                    timeout=35,
                )
                resp.raise_for_status()
                data = resp.json()
                results = data.get("sources", [])
                latency_ms = float(data.get("latency_ms", 0.0))
                answer = data.get("answer")
            except Exception:
                sdata = _direct_search(query, mode, alpha, page=1, page_size=top_k)
                results = sdata.get("results", [])
                latency_ms = float(sdata.get("stats", {}).get("query_time_ms", 0.0))
                answer = None
                if use_rag and results:
                    bullets = [
                        f"- [Doc {r['doc_id']}] {r['content'][:240].strip()}..."
                        for r in results[:3]
                    ]
                    answer = "Grounded summary from top PostgreSQL passages:\n" + "\n".join(bullets)

        for r in results:
            r["content_highlighted"] = highlight_terms(r.get("content", ""), query)

        ai_judge_comment = None
        if judge_mode == "ai":
            results, ai_judge_comment = _ai_judge_explain(query, results)

        return jsonify(
            {
                "query": query,
                "mode": mode,
                "rag": use_rag,
                "judge_mode": judge_mode,
                "latency_ms": latency_ms,
                "answer": answer,
                "ai_judge_comment": ai_judge_comment,
                "results": results,
            }
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/search", methods=["POST"])
def api_search():
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query", "")).strip()
    mode = str(payload.get("mode", "hybrid")).strip().lower()
    if mode not in ("hybrid", "rrf", "semantic", "keyword"):
        mode = "hybrid"
    alpha = max(0.0, min(1.0, float(payload.get("alpha", 0.5))))
    page = max(1, int(payload.get("page", 1)))
    page_size = min(1000, max(1, int(payload.get("page_size", 50))))
    if not query:
        return jsonify({"error": "Query is required"}), 400
    try:
        if MOUNTED_IN_FASTAPI:
            data = _direct_search(query, mode, alpha, page, page_size)
        else:
            try:
                resp = requests.post(
                    f"{FASTAPI_URL}/search",
                    json={"query": query, "mode": mode, "alpha": alpha, "page": page, "page_size": page_size},
                    timeout=15,
                )
                resp.raise_for_status()
                data = resp.json()
            except Exception:
                data = _direct_search(query, mode, alpha, page, page_size)
        for r in data.get("results", []):
            r["content_highlighted"] = highlight_terms(r.get("content", ""), query)
        return jsonify(data)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/compare", methods=["POST"])
def api_compare():
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query", "")).strip()
    alpha = max(0.0, min(1.0, float(payload.get("alpha", 0.5))))
    top_k = min(50, max(1, int(payload.get("top_k", 20))))
    if not query:
        return jsonify({"error": "Query is required"}), 400
    try:
        if MOUNTED_IN_FASTAPI:
            return jsonify(_direct_compare(query, alpha, top_k=top_k))
        try:
            resp = requests.post(
                f"{FASTAPI_URL}/compare",
                json={"query": query, "top_k": top_k, "alpha": alpha},
                timeout=25,
            )
            resp.raise_for_status()
            return jsonify(resp.json())
        except Exception:
            return jsonify(_direct_compare(query, alpha, top_k=top_k))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/arxiv/search", methods=["GET"])
def api_arxiv_search():
    from core.ingestion.arxiv_ingestor import (
        ARXIV_CATEGORIES,
        get_db_document_count,
        search_arxiv,
    )

    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    max_results = min(30, max(1, int(request.args.get("max_results", 12))))
    try:
        papers = search_arxiv(query=q, category=category, max_results=max_results)
        return jsonify(
            {
                "papers": papers,
                "categories": ARXIV_CATEGORIES,
                "total_db_docs": get_db_document_count(),
            }
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/arxiv/ingest", methods=["POST"])
def api_arxiv_ingest():
    from core.ingestion.arxiv_ingestor import ingest_arxiv_papers

    payload = request.get_json(silent=True) or {}
    download_pdf = bool(payload.get("download_pdf", True))
    max_chunks = min(200, max(5, int(payload.get("max_chunks_per_paper", 80))))

    papers = payload.get("papers")
    if not isinstance(papers, list):
        if payload.get("title") or payload.get("arxiv_id"):
            papers = [payload]
        else:
            return jsonify({"error": "Provide at least one arXiv paper to ingest."}), 400

    try:
        result = ingest_arxiv_papers(
            papers=papers,
            download_pdf=download_pdf,
            max_chunks_per_paper=max_chunks,
        )
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/db/stats", methods=["GET"])
def api_db_stats():
    from core.ingestion.arxiv_ingestor import get_db_document_count

    return jsonify({"total_db_docs": get_db_document_count()})


@app.route("/", methods=["GET"])
def home():
    return render_template("index.html")


@app.route("/document/<int:doc_id>", methods=["GET"])
def document_page(doc_id: int):
    q = request.args.get("q", "").strip()
    mode = request.args.get("mode", "hybrid")
    score = request.args.get("score", "")
    doc = {"doc_id": doc_id, "content": "", "language": "unknown", "created_at": ""}

    try:
        from core.db.db_connection import db_connection

        conn = db_connection()
        if conn:
            cur = conn.cursor()
            cur.execute("SELECT id, content, language, created_at FROM document WHERE id = %s", (doc_id,))
            row = cur.fetchone()
            cur.close()
            conn.close()
            if row:
                doc = {
                    "doc_id": int(row[0]),
                    "content": str(row[1] or ""),
                    "language": str(row[2] or "unknown"),
                    "created_at": str(row[3] or ""),
                }
    except Exception as exc:
        doc["content"] = f"Error loading document {doc_id}: {exc}"

    return render_template(
        "document.html",
        doc=doc,
        highlighted=highlight_terms(doc["content"], q) if q else html.escape(doc["content"]),
        query=q,
        mode=mode,
        score=score,
        model_name=MODEL_NAME,
    )


if __name__ == "__main__":
    port = int(os.getenv("FLASK_PORT", "8080"))
    app.run(host="127.0.0.1", port=port, debug=False)
