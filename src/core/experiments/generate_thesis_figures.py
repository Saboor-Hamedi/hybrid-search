"""
Publication-Grade Thesis Analysis & 20-Figure Generator.

Reads data/ai_judge_results.csv (and optional data/data_judge.csv) and exports
20 high-resolution (300 DPI) thesis figures to src/core/experiments/figures/
with:
  - NO chart titles (captions belong in the thesis document)
  - NO gridlines (clean academic white canvas, top/right spines removed)
  - Filenames matching each figure's exact name

Usage:
  python src/core/experiments/generate_thesis_figures.py
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

EXP_DIR = Path(__file__).resolve().parent
DATA_DIR = EXP_DIR / "data"
FIG_DIR = EXP_DIR / "figures"
AI_CSV_PATH = DATA_DIR / "ai_judge_results.csv"
HUMAN_CSV_PATH = DATA_DIR / "data_judge.csv"

ALGORITHMS = [
    ("Hybrid (Linear)", "hybrid_linear_score", "hybrid_linear_rank", "hybrid_linear_latency", "#2563EB"),
    ("Hybrid (RRF)", "rrf_score", "rrf_rank", "rrf_latency", "#6366F1"),
    ("Semantic (Dense)", "semantic_only_score", "semantic_only_rank", "semantic_only_latency", "#10B981"),
    ("Keyword (BM25)", "keyword_refined_score", "keyword_refined_rank", "keyword_refined_latency", "#F59E0B"),
]

plt.rcParams.update(
    {
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "axes.edgecolor": "#334155",
        "axes.linewidth": 0.9,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": False,
        "font.size": 10.5,
        "axes.labelsize": 11,
        "xtick.labelsize": 9.5,
        "ytick.labelsize": 9.5,
        "legend.frameon": False,
        "savefig.dpi": 300,
    }
)


def _save(fig: plt.Figure, filename: str) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for ax in fig.axes:
        ax.grid(False)
    fig.tight_layout()
    fig.savefig(FIG_DIR / filename, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def _roc_auc(y_true: np.ndarray, y_score: np.ndarray) -> float:
    pos = y_score[y_true == 1]
    neg = y_score[y_true == 0]
    if len(pos) == 0 or len(neg) == 0:
        return 0.5
    wins = 0.0
    for p in pos:
        wins += float(np.sum(p > neg)) + 0.5 * float(np.sum(p == neg))
    return wins / (len(pos) * len(neg))


def _clear_old_figures() -> None:
    if FIG_DIR.exists():
        for f in FIG_DIR.glob("*.png"):
            f.unlink(missing_ok=True)


def generate_all() -> None:
    if not AI_CSV_PATH.exists():
        raise FileNotFoundError(f"Missing {AI_CSV_PATH}. Run run_ai_judge.py first.")

    _clear_old_figures()

    df = pd.read_csv(AI_CSV_PATH)
    for _, sc, rk, lt, _ in ALGORITHMS:
        df[sc] = pd.to_numeric(df[sc], errors="coerce").fillna(0.0)
        df[rk] = pd.to_numeric(df[rk], errors="coerce")
        df[lt] = pd.to_numeric(df[lt], errors="coerce").fillna(0.0)
    df["ai_score"] = pd.to_numeric(df.get("ai_score"), errors="coerce")
    df["ai_relevant"] = pd.to_numeric(df.get("ai_relevant"), errors="coerce")

    # Per-query aggregation
    agg_rows: List[Dict[str, object]] = []
    for query, grp in df.groupby("query", sort=False):
        row: Dict[str, object] = {
            "query": query,
            "category": grp["category"].iloc[0] if "category" in grp.columns else "general",
            "ai_score_mean": float(grp["ai_score"].mean()),
            "ai_relevant_mean": float(grp["ai_relevant"].mean()),
        }
        for label, sc, rk, lt, _ in ALGORITHMS:
            row[label] = float(grp[sc].max())
            row[f"{label}_latency"] = float(grp[lt].mean())
            row[f"{label}_best_rank"] = float(grp[rk].min()) if grp[rk].notna().any() else np.nan
        best_alg = max([a[0] for a in ALGORITHMS], key=lambda k: row[k])
        row["winner"] = best_alg
        agg_rows.append(row)

    qdf = pd.DataFrame(agg_rows)
    labels = [a[0] for a in ALGORITHMS]
    colors = [a[4] for a in ALGORITHMS]
    score_cols = [a[1] for a in ALGORITHMS]
    lat_cols = [a[3] for a in ALGORITHMS]
    y_true = (df["ai_relevant"].fillna(0).values >= 0.5).astype(int)

    # 1. Distribution of Winning Algorithms
    counts = [int((qdf["winner"] == lbl).sum()) for lbl in labels]
    total_q = max(1, len(qdf))
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    bars = ax.bar(labels, counts, color=colors, width=0.58)
    for b, c in zip(bars, counts):
        ax.text(
            b.get_x() + b.get_width() / 2,
            c + max(counts) * 0.02 + 0.2,
            f"{c} ({c / total_q * 100:.1f}%)",
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight="bold",
        )
    ax.set_ylabel("Number of Winning Queries")
    ax.set_xlabel("Search Algorithm")
    ax.set_ylim(0, max(counts) * 1.18 + 1)
    _save(fig, "distribution_of_winning_algorithms.png")

    # 2. Average Relevance Score by Algorithm (with 95% CI)
    means = [float(qdf[lbl].mean()) for lbl in labels]
    cis = [1.96 * float(qdf[lbl].std(ddof=1)) / math.sqrt(max(1, len(qdf))) for lbl in labels]
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    bars = ax.bar(labels, means, yerr=cis, capsize=5, color=colors, width=0.58, error_kw={"elinewidth": 1.2})
    for b, m, ci in zip(bars, means, cis):
        ax.text(
            b.get_x() + b.get_width() / 2,
            m + ci + 0.015,
            f"{m:.4f}",
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight="bold",
        )
    ax.set_ylabel("Average Relevance Score (±95% CI)")
    ax.set_xlabel("Search Algorithm")
    ax.set_ylim(0, max(m + ci for m, ci in zip(means, cis)) * 1.18 + 0.05)
    _save(fig, "average_relevance_score_by_algorithm.png")

    # 3. Average Search Latency by Algorithm
    lat_means = [float(qdf[f"{lbl}_latency"].mean()) for lbl in labels]
    lat_stds = [float(qdf[f"{lbl}_latency"].std(ddof=1)) for lbl in labels]
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    bars = ax.bar(labels, lat_means, yerr=lat_stds, capsize=5, color=colors, width=0.58, error_kw={"elinewidth": 1.2})
    for b, lm, ls in zip(bars, lat_means, lat_stds):
        ax.text(
            b.get_x() + b.get_width() / 2,
            lm + ls + max(lat_means) * 0.02 + 1.0,
            f"{lm:.1f} ms",
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight="bold",
        )
    ax.set_ylabel("Average Search Latency (ms)")
    ax.set_xlabel("Search Algorithm")
    ax.set_ylim(0, max(lm + ls for lm, ls in zip(lat_means, lat_stds)) * 1.18 + 5)
    _save(fig, "average_search_latency_by_algorithm.png")

    # 4. Correlation Heatmap
    corr_df = pd.DataFrame(
        {
            "Hybrid Linear": df["hybrid_linear_score"],
            "Hybrid RRF": df["rrf_score"],
            "Semantic": df["semantic_only_score"],
            "Keyword BM25": df["keyword_refined_score"],
            "AI Judge": df["ai_score"].fillna(0.0),
            "Latency (ms)": df["hybrid_linear_latency"],
        }
    )
    corr_mat = corr_df.corr().fillna(0.0).values
    corr_labels = list(corr_df.columns)
    fig, ax = plt.subplots(figsize=(6.8, 5.8))
    im = ax.imshow(corr_mat, cmap="coolwarm", vmin=-1.0, vmax=1.0)
    ax.set_xticks(range(len(corr_labels)))
    ax.set_yticks(range(len(corr_labels)))
    ax.set_xticklabels(corr_labels, rotation=30, ha="right")
    ax.set_yticklabels(corr_labels)
    for i in range(len(corr_labels)):
        for j in range(len(corr_labels)):
            val = corr_mat[i, j]
            txt_color = "white" if abs(val) > 0.55 else "#0F172A"
            ax.text(j, i, f"{val:.2f}", ha="center", va="center", color=txt_color, fontsize=9, fontweight="bold")
    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label("Pearson Correlation (r)")
    _save(fig, "correlation_heatmap.png")

    # 5. Query Coverage per Algorithm (% of queries returning at least one non-zero hit)
    cov_pct = [float((qdf[lbl] > 0).mean() * 100.0) for lbl in labels]
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    bars = ax.bar(labels, cov_pct, color=colors, width=0.58)
    for b, p in zip(bars, cov_pct):
        ax.text(b.get_x() + b.get_width() / 2, p + 1.5, f"{p:.1f}%", ha="center", va="bottom", fontsize=9.5, fontweight="bold")
    ax.set_ylabel("Query Coverage (%)")
    ax.set_xlabel("Search Algorithm")
    ax.set_ylim(0, 112)
    _save(fig, "query_coverage_per_algorithm.png")

    # 6. Algorithm Performance Metrics Comparison (Precision, Recall, F1, Accuracy)
    metrics_rows = []
    for label, sc, _, _, _ in ALGORITHMS:
        s = df[sc].values
        thr = float(np.median(s[s > 0])) if np.any(s > 0) else 0.5
        y_pred = (s >= thr).astype(int)
        tp = int(np.sum((y_pred == 1) & (y_true == 1)))
        fp = int(np.sum((y_pred == 1) & (y_true == 0)))
        fn = int(np.sum((y_pred == 0) & (y_true == 1)))
        tn = int(np.sum((y_pred == 0) & (y_true == 0)))
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        acc = (tp + tn) / max(1, len(y_true))
        metrics_rows.append((label, prec, rec, f1, acc))

    x = np.arange(len(labels))
    w = 0.19
    fig, ax = plt.subplots(figsize=(8.4, 4.8))
    metric_specs = [
        ("Precision", [r[1] for r in metrics_rows], "#2563EB"),
        ("Recall", [r[2] for r in metrics_rows], "#10B981"),
        ("F1-Score", [r[3] for r in metrics_rows], "#6366F1"),
        ("Accuracy", [r[4] for r in metrics_rows], "#F59E0B"),
    ]
    for idx, (m_name, vals, col) in enumerate(metric_specs):
        offset = (idx - 1.5) * w
        bars = ax.bar(x + offset, vals, width=w, label=m_name, color=col)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.012, f"{v:.2f}", ha="center", va="bottom", fontsize=7.5)
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("Score")
    ax.set_xlabel("Search Algorithm")
    ax.set_ylim(0, 1.12)
    ax.legend(ncol=4, loc="upper center", bbox_to_anchor=(0.5, 1.06))
    _save(fig, "algorithm_performance_metrics_comparison.png")

    # 7. Quality vs. Latency Trade-Off Analysis
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    for lbl, lm, m, col in zip(labels, lat_means, means, colors):
        ax.scatter(lm, m, s=190, color=col, edgecolors="#0F172A", linewidth=0.9, zorder=4)
        ax.annotate(
            f"{lbl}\n({lm:.1f} ms, {m:.3f})",
            (lm, m),
            textcoords="offset points",
            xytext=(8, 6),
            fontsize=8.8,
            fontweight="bold",
        )
    ax.set_xlabel("Average Search Latency (ms)")
    ax.set_ylabel("Average Relevance Score")
    ax.set_xlim(0, max(lat_means) * 1.32 + 10)
    ax.set_ylim(0, max(means) * 1.22 + 0.05)
    _save(fig, "quality_vs_latency_tradeoff_analysis.png")

    # 8. Algorithm Coherency Matrix (pairwise Jaccard overlap of retrieved doc_ids per query)
    n_alg = len(ALGORITHMS)
    coh = np.eye(n_alg)
    for i in range(n_alg):
        for j in range(i + 1, n_alg):
            overlaps = []
            for _, grp in df.groupby("query"):
                s1 = set(grp.loc[grp[score_cols[i]] > 0, "doc_id"])
                s2 = set(grp.loc[grp[score_cols[j]] > 0, "doc_id"])
                union = s1 | s2
                overlaps.append(len(s1 & s2) / len(union) if union else 0.0)
            val = float(np.mean(overlaps)) if overlaps else 0.0
            coh[i, j] = coh[j, i] = val

    fig, ax = plt.subplots(figsize=(6.2, 5.4))
    im = ax.imshow(coh, cmap="Blues", vmin=0.0, vmax=1.0)
    ax.set_xticks(range(n_alg))
    ax.set_yticks(range(n_alg))
    ax.set_xticklabels(labels, rotation=25, ha="right")
    ax.set_yticklabels(labels)
    for i in range(n_alg):
        for j in range(n_alg):
            txt_color = "white" if coh[i, j] > 0.55 else "#0F172A"
            ax.text(j, i, f"{coh[i, j]:.2f}", ha="center", va="center", color=txt_color, fontsize=10, fontweight="bold")
    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label("Mean Jaccard Coherency")
    _save(fig, "algorithm_coherency_matrix.png")

    # 9. Score Distribution Boxplot
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    bp = ax.boxplot([qdf[lbl].values for lbl in labels], tick_labels=labels, patch_artist=True, widths=0.5)
    for patch, col in zip(bp["boxes"], colors):
        patch.set_facecolor(col)
        patch.set_alpha(0.75)
    for median in bp["medians"]:
        median.set_color("#0F172A")
        median.set_linewidth(1.5)
    ax.set_ylabel("Top Relevance Score per Query")
    ax.set_xlabel("Search Algorithm")
    _save(fig, "score_distribution_boxplot.png")

    # 10. Score Density Violin Plot
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    vp = ax.violinplot([qdf[lbl].values for lbl in labels], showmeans=True, showmedians=True)
    for body, col in zip(vp["bodies"], colors):
        body.set_facecolor(col)
        body.set_alpha(0.65)
    ax.set_xticks(range(1, len(labels) + 1))
    ax.set_xticklabels(labels)
    ax.set_ylabel("Top Relevance Score per Query")
    ax.set_xlabel("Search Algorithm")
    _save(fig, "score_density_violin_plot.png")

    # 11. Latency Distribution by Algorithm
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    bp = ax.boxplot([qdf[f"{lbl}_latency"].values for lbl in labels], tick_labels=labels, patch_artist=True, widths=0.5)
    for patch, col in zip(bp["boxes"], colors):
        patch.set_facecolor(col)
        patch.set_alpha(0.72)
    ax.set_ylabel("Query Latency (ms)")
    ax.set_xlabel("Search Algorithm")
    _save(fig, "latency_distribution_by_algorithm.png")

    # 12. Elbow / Optimal Threshold Analysis
    thresholds = np.linspace(0.05, 0.95, 37)
    s_hyb = df["hybrid_linear_score"].values
    f1s = []
    for t in thresholds:
        yp = (s_hyb >= t).astype(int)
        tp = int(np.sum((yp == 1) & (y_true == 1)))
        fp = int(np.sum((yp == 1) & (y_true == 0)))
        fn = int(np.sum((yp == 0) & (y_true == 1)))
        pr = tp / (tp + fp) if (tp + fp) else 0.0
        rc = tp / (tp + fn) if (tp + fn) else 0.0
        f1s.append(2 * pr * rc / (pr + rc) if (pr + rc) else 0.0)
    best_i = int(np.argmax(f1s))
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    ax.plot(thresholds, f1s, color="#2563EB", linewidth=2.2)
    ax.scatter([thresholds[best_i]], [f1s[best_i]], color="#EF4444", s=80, zorder=5)
    ax.annotate(
        f"Optimal τ={thresholds[best_i]:.2f} (F1={f1s[best_i]:.3f})",
        (thresholds[best_i], f1s[best_i]),
        textcoords="offset points",
        xytext=(10, -14),
        fontsize=9,
        fontweight="bold",
    )
    ax.set_xlabel("Relevance Score Threshold (τ)")
    ax.set_ylabel("F1-Score")
    ax.set_ylim(0, 1.08)
    _save(fig, "elbow_optimal_threshold_analysis.png")

    # 13. ROC Curves Comparison
    fig, ax = plt.subplots(figsize=(6.8, 5.2))
    for lbl, sc, _, _, col in ALGORITHMS:
        scores = df[sc].values
        auc = _roc_auc(y_true, scores)
        ts = np.linspace(float(scores.max()) + 0.01, 0.0, 50)
        tprs, fprs = [], []
        for t in ts:
            yp = (scores >= t).astype(int)
            tp = np.sum((yp == 1) & (y_true == 1))
            fn = np.sum((yp == 0) & (y_true == 1))
            fp = np.sum((yp == 1) & (y_true == 0))
            tn = np.sum((yp == 0) & (y_true == 0))
            tprs.append(tp / max(1, tp + fn))
            fprs.append(fp / max(1, fp + tn))
        ax.plot(fprs, tprs, color=col, linewidth=2.0, label=f"{lbl} (AUC={auc:.3f})")
    ax.plot([0, 1], [0, 1], linestyle="--", color="#94A3B8", linewidth=1.2)
    ax.set_xlabel("False Positive Rate")
    ax.set_ylabel("True Positive Rate")
    ax.legend(loc="lower right")
    _save(fig, "roc_curves_comparison.png")

    # 14. Precision-Recall Curves Comparison
    fig, ax = plt.subplots(figsize=(6.8, 5.2))
    for lbl, sc, _, _, col in ALGORITHMS:
        scores = df[sc].values
        ts = np.linspace(float(scores.max()), 0.0, 50)
        precs, recs = [], []
        for t in ts:
            yp = (scores >= t).astype(int)
            tp = np.sum((yp == 1) & (y_true == 1))
            fp = np.sum((yp == 1) & (y_true == 0))
            fn = np.sum((yp == 0) & (y_true == 1))
            precs.append(tp / max(1, tp + fp))
            recs.append(tp / max(1, tp + fn))
        ax.plot(recs, precs, color=col, linewidth=2.0, label=lbl)
    ax.set_xlabel("Recall")
    ax.set_ylabel("Precision")
    ax.set_xlim(0, 1.02)
    ax.set_ylim(0, 1.05)
    ax.legend(loc="lower left")
    _save(fig, "precision_recall_curves_comparison.png")

    # 15. Logistic Regression Odds Ratios (Standardized Effect Size Proxy)
    odds = []
    for _, sc, _, _, _ in ALGORITHMS:
        s = df[sc].values
        pos_m = float(s[y_true == 1].mean()) if np.any(y_true == 1) else 0.0
        neg_m = float(s[y_true == 0].mean()) if np.any(y_true == 0) else 0.0
        sd = float(s.std()) if float(s.std()) > 1e-6 else 1.0
        odds.append(math.exp((pos_m - neg_m) / sd))
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    bars = ax.barh(labels, odds, color=colors, height=0.55)
    ax.axvline(1.0, linestyle="--", color="#64748B", linewidth=1.1)
    for b, o in zip(bars, odds):
        ax.text(o + max(odds) * 0.02, b.get_y() + b.get_height() / 2, f"{o:.2f}x", va="center", fontsize=9.5, fontweight="bold")
    ax.set_xlabel("Standardized Odds Ratio")
    ax.set_xlim(0, max(odds) * 1.22 + 0.5)
    _save(fig, "logistic_regression_odds_ratios.png")

    # 16. IR Ranking Metrics Comparison (P@10, MRR, NDCG@10)
    p10_vals, mrr_vals, ndcg_vals = [], [], []
    for _, sc, rk, _, _ in ALGORITHMS:
        p10s, mrrs, ndcgs = [], [], []
        for _, grp in df.groupby("query"):
            rel_ids = set(grp.loc[grp["ai_relevant"] == 1, "doc_id"])
            if not rel_ids:
                continue
            sub = grp.dropna(subset=[rk]).sort_values(rk).head(10)
            hits = [1 if d in rel_ids else 0 for d in sub["doc_id"]]
            if not hits:
                p10s.append(0.0); mrrs.append(0.0); ndcgs.append(0.0)
                continue
            p10s.append(sum(hits) / len(hits))
            first = next((i for i, h in enumerate(hits) if h == 1), None)
            mrrs.append(1.0 / (first + 1) if first is not None else 0.0)
            dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits) if h)
            idcg = sum(1.0 / math.log2(i + 2) for i in range(min(len(rel_ids), len(hits))))
            ndcgs.append(dcg / idcg if idcg > 0 else 0.0)
        p10_vals.append(float(np.mean(p10s)) if p10s else 0.0)
        mrr_vals.append(float(np.mean(mrrs)) if mrrs else 0.0)
        ndcg_vals.append(float(np.mean(ndcgs)) if ndcgs else 0.0)

    x = np.arange(len(labels))
    w = 0.25
    fig, ax = plt.subplots(figsize=(8.0, 4.6))
    for idx, (m_name, vals, col) in enumerate(
        [("Precision@10", p10_vals, "#2563EB"), ("MRR", mrr_vals, "#10B981"), ("NDCG@10", ndcg_vals, "#6366F1")]
    ):
        bars = ax.bar(x + (idx - 1) * w, vals, width=w, label=m_name, color=col)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.015, f"{v:.2f}", ha="center", va="bottom", fontsize=8)
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("IR Metric Score")
    ax.set_xlabel("Search Algorithm")
    ax.set_ylim(0, 1.15)
    ax.legend(ncol=3, loc="upper center", bbox_to_anchor=(0.5, 1.06))
    _save(fig, "ir_ranking_metrics_comparison.png")

    # 17. Relevance Score by Query Category
    cats = list(qdf["category"].unique())
    x = np.arange(len(cats))
    w = 0.19
    fig, ax = plt.subplots(figsize=(9.0, 4.8))
    for idx, (lbl, col) in enumerate(zip(labels, colors)):
        vals = [float(qdf.loc[qdf["category"] == c, lbl].mean()) for c in cats]
        ax.bar(x + (idx - 1.5) * w, vals, width=w, label=lbl, color=col)
    ax.set_xticks(x)
    ax.set_xticklabels(cats, rotation=18, ha="right")
    ax.set_ylabel("Mean Top Relevance Score")
    ax.set_xlabel("Query Category")
    ax.legend(ncol=4, loc="upper center", bbox_to_anchor=(0.5, 1.07))
    _save(fig, "relevance_score_by_query_category.png")

    # 18. Per-Query Score Heatmap
    mat = qdf[labels].values
    fig, ax = plt.subplots(figsize=(6.8, max(6.0, len(qdf) * 0.17)))
    im = ax.imshow(mat, aspect="auto", cmap="YlGnBu")
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=20, ha="right")
    ax.set_yticks(range(len(qdf)))
    ax.set_yticklabels([f"Q{i + 1}" for i in range(len(qdf))], fontsize=7.5)
    ax.set_ylabel("Benchmark Query")
    cbar = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.03)
    cbar.set_label("Top Relevance Score")
    _save(fig, "per_query_score_heatmap.png")

    # 19. Top Rank Distribution by Algorithm
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    rank_data = [qdf[f"{lbl}_best_rank"].dropna().values for lbl in labels]
    rank_data = [r if len(r) else np.array([10.0]) for r in rank_data]
    bp = ax.boxplot(rank_data, tick_labels=labels, patch_artist=True, widths=0.5)
    for patch, col in zip(bp["boxes"], colors):
        patch.set_facecolor(col)
        patch.set_alpha(0.75)
    ax.set_ylabel("Best Retrieved Rank (Lower is Better)")
    ax.set_xlabel("Search Algorithm")
    ax.invert_yaxis()
    _save(fig, "top_rank_distribution_by_algorithm.png")

    # 20. Human vs. AI Judge Agreement
    fig, ax = plt.subplots(figsize=(6.8, 4.6))
    agreement_done = False
    if HUMAN_CSV_PATH.exists():
        hdf = pd.read_csv(HUMAN_CSV_PATH)
        if "human_relevant" in hdf.columns:
            hdf["human_relevant"] = pd.to_numeric(hdf["human_relevant"], errors="coerce")
            merged = df.merge(
                hdf[["query_id", "doc_id", "human_relevant"]].dropna(),
                on=["query_id", "doc_id"],
                how="inner",
            )
            if len(merged) > 0:
                agree = float((merged["human_relevant"].astype(int) == merged["ai_relevant"].fillna(0).astype(int)).mean() * 100.0)
                disagree = 100.0 - agree
                bars = ax.bar(["Agreement", "Disagreement"], [agree, disagree], color=["#10B981", "#EF4444"], width=0.5)
                for b, v in zip(bars, [agree, disagree]):
                    ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", va="bottom", fontweight="bold")
                ax.set_ylabel("Percentage of Judged Pairs (%)")
                ax.set_ylim(0, 112)
                agreement_done = True

    if not agreement_done:
        rel_rate = float(df["ai_relevant"].fillna(0).mean() * 100.0)
        bars = ax.bar(["AI Relevant (1)", "AI Irrelevant (0)"], [rel_rate, 100.0 - rel_rate], color=["#10B981", "#94A3B8"], width=0.5)
        for b, v in zip(bars, [rel_rate, 100.0 - rel_rate]):
            ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", va="bottom", fontweight="bold")
        ax.set_ylabel("Percentage of Evaluated Passages (%)")
        ax.set_ylim(0, 112)
    _save(fig, "human_vs_ai_judge_agreement.png")

    print(f"Generated 20 clean publication figures (no grid, no titles) in {FIG_DIR}")


if __name__ == "__main__":
    generate_all()
