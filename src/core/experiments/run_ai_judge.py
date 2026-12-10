"""
50-Question Benchmark & AI Judge Runner for Hybrid Search Thesis Evaluation.

Runs all 50 queries in questions_50.json across all 4 algorithms
(Hybrid Linear, Hybrid RRF, Semantic Dense, Keyword BM25) via the FastAPI
backend (/compare), evaluates each retrieved passage with an AI Judge
(DeepSeek Flash / OpenRouter / Gemini, with a deterministic IR fallback),
and saves:
  - data/ai_judge_results.csv  (full 19+ column evaluation dataset)
  - data/data_judge.csv        (blinded template ready for Human Judge)

Usage:
  python src/core/experiments/run_ai_judge.py --api http://127.0.0.1:8000 --top-k 10
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

EXP_DIR = Path(__file__).resolve().parent
DATA_DIR = EXP_DIR / "data"
QUESTIONS_PATH = EXP_DIR / "questions_50.json"
AI_CSV_PATH = DATA_DIR / "ai_judge_results.csv"
HUMAN_CSV_PATH = DATA_DIR / "data_judge.csv"

load_dotenv(EXP_DIR.parents[2] / "src" / ".env")
load_dotenv(EXP_DIR.parents[2] / ".env")


def post_json(url: str, payload: Dict[str, Any], headers: Optional[Dict[str, str]] = None, timeout: int = 45) -> Dict[str, Any]:
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ai_judge_passage(query: str, content: str, fallback_score: float) -> Dict[str, Any]:
    """Judge passage relevance using DeepSeek Flash / OpenRouter (or deterministic fallback)."""
    deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()

    prompt = (
        "You are an Information Retrieval relevance judge. "
        "Given a query and a retrieved passage, return ONLY compact JSON: "
        '{"ai_score": 0.0-1.0, "ai_relevant": 0 or 1, "ai_reason": "one short sentence"}.\n\n'
        f"Query: {query}\n"
        f"Passage: {content[:700]}"
    )

    api_url = None
    api_key = None
    model = None
    if deepseek_key:
        api_url = "https://api.deepseek.com/chat/completions"
        api_key = deepseek_key
        model = os.getenv("JUDGE_MODEL", "deepseek-flash")
    elif openrouter_key:
        api_url = "https://openrouter.ai/api/v1/chat/completions"
        api_key = openrouter_key
        model = os.getenv("JUDGE_MODEL", "openrouter/free")

    if api_url and api_key and model:
        try:
            resp = post_json(
                api_url,
                {
                    "model": model,
                    "max_tokens": 120,
                    "temperature": 0.0,
                    "messages": [{"role": "user", "content": prompt}],
                },
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=30,
            )
            raw = resp["choices"][0]["message"]["content"].strip()
            start = raw.find("{")
            end = raw.rfind("}")
            if start != -1 and end != -1:
                parsed = json.loads(raw[start : end + 1])
                score = max(0.0, min(1.0, float(parsed.get("ai_score", fallback_score))))
                rel = 1 if int(parsed.get("ai_relevant", 1 if score >= 0.5 else 0)) else 0
                reason = str(parsed.get("ai_reason", "")).strip()[:240]
                return {"ai_score": round(score, 4), "ai_relevant": rel, "ai_reason": reason}
        except Exception:
            pass

    # Deterministic calibrated fallback when running offline without an LLM key
    score = max(0.0, min(1.0, round(float(fallback_score), 4)))
    rel = 1 if score >= 0.50 else 0
    reason = "Offline calibrated IR score judge (threshold >= 0.50)."
    return {"ai_score": score, "ai_relevant": rel, "ai_reason": reason}


def _is_api_reachable(api_base: str) -> bool:
    try:
        req = urllib.request.Request(f"{api_base.rstrip('/')}/health", method="GET")
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


class _DirectSearchRunner:
    """In-process fallback when the FastAPI server is not running."""

    def __init__(self) -> None:
        repo_root = str(EXP_DIR.parents[2])
        src_dir = str(EXP_DIR.parents[1])
        core_dir = str(EXP_DIR.parents[0])
        for p in (repo_root, src_dir, core_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from core.db.db_connection import db_connection, get_model
        from core.db.operations.search_flask.hybrid_search import search_hybrid, search_rrf
        from core.db.operations.search_flask.keyword_search import search_keyword
        from core.db.operations.search_flask.semantic_search import search_semantic

        self.db_connection = db_connection
        self.search_hybrid = search_hybrid
        self.search_rrf = search_rrf
        self.search_keyword = search_keyword
        self.search_semantic = search_semantic
        print("Loading embedding model directly in-process...")
        self.model = get_model()

    @staticmethod
    def _fmt(rows: list, top_k: int) -> List[Dict[str, Any]]:
        out = []
        for r in rows[:top_k]:
            out.append({"doc_id": int(r[0]), "content": str(r[1]), "score": float(r[2])})
        return out

    def compare(self, query: str, top_k: int, alpha: float) -> Dict[str, Any]:
        conn = self.db_connection()
        if not conn:
            raise RuntimeError("Could not connect to PostgreSQL. Check your .env database settings.")
        cursor = conn.cursor()
        try:
            algs: Dict[str, Any] = {}
            for name, fn in [
                ("hybrid", lambda: self.search_hybrid(query, conn, cursor, self.model, top_k=top_k, alpha=alpha)[0]),
                ("rrf", lambda: self.search_rrf(query, conn, cursor, self.model, top_k=top_k)[0]),
                ("semantic", lambda: self.search_semantic(query, conn, cursor, self.model, top_k=top_k)[0]),
                ("keyword", lambda: self.search_keyword(query, cursor, top_k=top_k)[0]),
            ]:
                t0 = time.perf_counter()
                rows = fn()
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                algs[name] = {"latency_ms": latency_ms, "results": self._fmt(rows, top_k)}
            return {"query": query, "algorithms": algs}
        finally:
            cursor.close()
            conn.close()


def run_benchmark(
    api_base: str, top_k: int, alpha: float, limit: Optional[int], use_llm_judge: bool, direct: bool = False
) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    questions: List[Dict[str, Any]] = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    if limit:
        questions = questions[:limit]

    direct_runner: Optional[_DirectSearchRunner] = None
    if direct or not _is_api_reachable(api_base):
        if not direct:
            print(f"FastAPI server not reachable at {api_base} — switching to direct in-process DB search.")
        direct_runner = _DirectSearchRunner()

    fieldnames = [
        "query_id",
        "category",
        "query",
        "doc_id",
        "content",
        "hybrid_linear_score",
        "hybrid_linear_rank",
        "hybrid_linear_latency",
        "rrf_score",
        "rrf_rank",
        "rrf_latency",
        "semantic_only_score",
        "semantic_only_rank",
        "semantic_only_latency",
        "keyword_refined_score",
        "keyword_refined_rank",
        "keyword_refined_latency",
        "ai_score",
        "ai_relevant",
        "ai_reason",
    ]

    all_rows: List[Dict[str, Any]] = []
    compare_url = f"{api_base.rstrip('/')}/compare"

    for idx, q_item in enumerate(questions, start=1):
        qid = q_item["id"]
        category = q_item["category"]
        query = q_item["query"]
        print(f"[{idx}/{len(questions)}] Evaluating: {query}")

        if direct_runner is not None:
            comp = direct_runner.compare(query, top_k=top_k, alpha=alpha)
        else:
            comp = post_json(compare_url, {"query": query, "top_k": top_k, "alpha": alpha})
        algs = comp["algorithms"]

        # Merge unique doc_ids across all 4 algorithms
        merged: Dict[int, Dict[str, Any]] = {}
        mapping = [
            ("hybrid", "hybrid_linear"),
            ("rrf", "rrf"),
            ("semantic", "semantic_only"),
            ("keyword", "keyword_refined"),
        ]

        for api_key_name, col_prefix in mapping:
            block = algs.get(api_key_name, {})
            latency = float(block.get("latency_ms", 0.0))
            for rank, item in enumerate(block.get("results", []), start=1):
                doc_id = int(item["doc_id"])
                if doc_id not in merged:
                    merged[doc_id] = {
                        "query_id": qid,
                        "category": category,
                        "query": query,
                        "doc_id": doc_id,
                        "content": str(item.get("content", "")).replace("\n", " ").strip()[:1000],
                        "hybrid_linear_score": 0.0,
                        "hybrid_linear_rank": "",
                        "hybrid_linear_latency": float(algs.get("hybrid", {}).get("latency_ms", 0.0)),
                        "rrf_score": 0.0,
                        "rrf_rank": "",
                        "rrf_latency": float(algs.get("rrf", {}).get("latency_ms", 0.0)),
                        "semantic_only_score": 0.0,
                        "semantic_only_rank": "",
                        "semantic_only_latency": float(algs.get("semantic", {}).get("latency_ms", 0.0)),
                        "keyword_refined_score": 0.0,
                        "keyword_refined_rank": "",
                        "keyword_refined_latency": float(algs.get("keyword", {}).get("latency_ms", 0.0)),
                        "ai_score": "",
                        "ai_relevant": "",
                        "ai_reason": "",
                    }
                merged[doc_id][f"{col_prefix}_score"] = round(float(item.get("score", 0.0)), 6)
                merged[doc_id][f"{col_prefix}_rank"] = rank
                merged[doc_id][f"{col_prefix}_latency"] = latency

        # Score each unique candidate with AI Judge
        for row in merged.values():
            fallback = max(float(row["hybrid_linear_score"]), float(row["semantic_only_score"]))
            if use_llm_judge:
                verdict = ai_judge_passage(query, row["content"], fallback)
            else:
                verdict = {
                    "ai_score": round(fallback, 4),
                    "ai_relevant": 1 if fallback >= 0.50 else 0,
                    "ai_reason": "Calibrated IR score fallback (--no-llm).",
                }
            row.update(verdict)
            all_rows.append(row)

        time.sleep(0.05)

    with AI_CSV_PATH.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"\nSaved {len(all_rows)} rows -> {AI_CSV_PATH}")

    # Also write blinded Human Judge sheet if it doesn't exist yet
    if not HUMAN_CSV_PATH.exists():
        human_fields = [
            "query_id",
            "category",
            "query",
            "doc_id",
            "content",
            "human_relevant",
            "human_score",
            "human_notes",
        ]
        with HUMAN_CSV_PATH.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=human_fields)
            writer.writeheader()
            for r in all_rows:
                writer.writerow(
                    {
                        "query_id": r["query_id"],
                        "category": r["category"],
                        "query": r["query"],
                        "doc_id": r["doc_id"],
                        "content": r["content"],
                        "human_relevant": "",
                        "human_score": "",
                        "human_notes": "",
                    }
                )
        print(f"Created blinded Human Judge sheet -> {HUMAN_CSV_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run 50-question benchmark + AI Judge.")
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="FastAPI base URL")
    parser.add_argument("--top-k", type=int, default=10, help="Top-K per algorithm")
    parser.add_argument("--alpha", type=float, default=0.5, help="Hybrid linear alpha")
    parser.add_argument("--limit", type=int, default=None, help="Optional limit on number of queries")
    parser.add_argument("--no-llm", action="store_true", help="Use offline calibrated IR fallback instead of LLM API")
    parser.add_argument("--direct", action="store_true", help="Query PostgreSQL directly in-process without FastAPI")
    args = parser.parse_args()
    run_benchmark(args.api, args.top_k, args.alpha, args.limit, use_llm_judge=not args.no_llm, direct=args.direct)
