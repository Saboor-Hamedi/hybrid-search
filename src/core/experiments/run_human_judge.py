"""
Human Judge (`data_judge.csv`) Manager & AI-vs-Human Agreement Evaluator.

Computes inter-rater reliability (Cohen's Kappa, Pairwise Agreement %) and
per-algorithm IR metrics (Precision@K, Recall@K, MRR, NDCG@K) comparing
human relevance labels in data/data_judge.csv against data/ai_judge_results.csv.

Usage:
  python src/core/experiments/run_human_judge.py --score
"""

from __future__ import annotations

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

EXP_DIR = Path(__file__).resolve().parent
DATA_DIR = EXP_DIR / "data"
AI_CSV_PATH = DATA_DIR / "ai_judge_results.csv"
HUMAN_CSV_PATH = DATA_DIR / "data_judge.csv"
AGREEMENT_CSV_PATH = DATA_DIR / "human_vs_ai_agreement.csv"


def cohens_kappa(y_human: List[int], y_ai: List[int]) -> float:
    n = len(y_human)
    if n == 0:
        return 0.0
    tp = sum(1 for h, a in zip(y_human, y_ai) if h == 1 and a == 1)
    tn = sum(1 for h, a in zip(y_human, y_ai) if h == 0 and a == 0)
    fp = sum(1 for h, a in zip(y_human, y_ai) if h == 0 and a == 1)
    fn = sum(1 for h, a in zip(y_human, y_ai) if h == 1 and a == 0)
    po = (tp + tn) / n
    p_yes = ((tp + fn) / n) * ((tp + fp) / n)
    p_no = ((tn + fp) / n) * ((tn + fn) / n)
    pe = p_yes + p_no
    if abs(1.0 - pe) < 1e-9:
        return 1.0
    return (po - pe) / (1.0 - pe)


def compute_ir_metrics(ranked_doc_ids: List[int], relevant_set: set[int], k: int = 10) -> Tuple[float, float, float]:
    top = ranked_doc_ids[:k]
    if not top or not relevant_set:
        return 0.0, 0.0, 0.0
    hits = [1 if d in relevant_set else 0 for d in top]
    p_at_k = sum(hits) / len(top)
    first_rel = next((i for i, h in enumerate(hits) if h == 1), None)
    mrr = 1.0 / (first_rel + 1) if first_rel is not None else 0.0
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits) if h)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(len(relevant_set), len(top))))
    ndcg = dcg / idcg if idcg > 0 else 0.0
    return p_at_k, mrr, ndcg


def evaluate_human_vs_ai() -> None:
    if not AI_CSV_PATH.exists():
        raise FileNotFoundError(f"Missing {AI_CSV_PATH}. Run run_ai_judge.py first.")
    if not HUMAN_CSV_PATH.exists():
        raise FileNotFoundError(f"Missing {HUMAN_CSV_PATH}. Run run_ai_judge.py first to generate template.")

    ai_rows = list(csv.DictReader(AI_CSV_PATH.open("r", encoding="utf-8")))
    human_rows = list(csv.DictReader(HUMAN_CSV_PATH.open("r", encoding="utf-8")))

    human_map: Dict[Tuple[str, str], int] = {}
    for r in human_rows:
        val = str(r.get("human_relevant", "")).strip()
        if val in ("0", "1"):
            human_map[(str(r["query_id"]), str(r["doc_id"]))] = int(val)

    y_h: List[int] = []
    y_a: List[int] = []
    by_query: Dict[str, List[dict]] = defaultdict(list)

    for r in ai_rows:
        key = (str(r["query_id"]), str(r["doc_id"]))
        by_query[str(r["query_id"])].append(r)
        ai_val = str(r.get("ai_relevant", "")).strip()
        if key in human_map and ai_val in ("0", "1"):
            y_h.append(human_map[key])
            y_a.append(int(ai_val))

    if not y_h:
        print("No human_relevant labels (0/1) filled in data_judge.csv yet.")
        print(f"Open {HUMAN_CSV_PATH}, fill human_relevant (0 or 1), then re-run --score.")
        return

    agreement = sum(1 for h, a in zip(y_h, y_a) if h == a) / len(y_h)
    kappa = cohens_kappa(y_h, y_a)
    print(f"Paired judgments : {len(y_h)}")
    print(f"Pairwise Agree % : {agreement * 100:.2f}%")
    print(f"Cohen's Kappa    : {kappa:.4f}")

    alg_cols = [
        ("Hybrid (Linear)", "hybrid_linear_rank"),
        ("Hybrid (RRF)", "rrf_rank"),
        ("Semantic (Dense)", "semantic_only_rank"),
        ("Keyword (BM25)", "keyword_refined_rank"),
    ]

    summary_rows = []
    for label, rank_col in alg_cols:
        p_vals, mrr_vals, ndcg_vals = [], [], []
        for qid, qrows in by_query.items():
            rel_set = {
                int(r["doc_id"])
                for r in qrows
                if human_map.get((qid, str(r["doc_id"]))) == 1
            }
            if not rel_set:
                continue
            ranked = sorted(
                (r for r in qrows if str(r.get(rank_col, "")).strip().isdigit()),
                key=lambda x: int(x[rank_col]),
            )
            p_k, mrr, ndcg = compute_ir_metrics([int(r["doc_id"]) for r in ranked], rel_set, k=10)
            p_vals.append(p_k)
            mrr_vals.append(mrr)
            ndcg_vals.append(ndcg)

        summary_rows.append(
            {
                "algorithm": label,
                "queries_judged": len(p_vals),
                "precision_at_10": round(sum(p_vals) / max(1, len(p_vals)), 4),
                "mrr": round(sum(mrr_vals) / max(1, len(mrr_vals)), 4),
                "ndcg_at_10": round(sum(ndcg_vals) / max(1, len(ndcg_vals)), 4),
                "human_ai_agreement": round(agreement, 4),
                "cohens_kappa": round(kappa, 4),
            }
        )

    with AGREEMENT_CSV_PATH.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        writer.writeheader()
        writer.writerows(summary_rows)

    print(f"Saved agreement & human-judged IR metrics -> {AGREEMENT_CSV_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate Human Judge (data_judge.csv) vs AI Judge.")
    parser.add_argument("--score", action="store_true", help="Compute Cohen's Kappa & IR metrics")
    args = parser.parse_args()
    evaluate_human_vs_ai()
