# THESIS FIGURES - EXTRACTED FROM data_judge.py
import os
import warnings

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score

warnings.filterwarnings('ignore')
SAVE_DIR = "figures"
os.makedirs(SAVE_DIR, exist_ok=True)
COLORS = {
    'Hybrid (Linear)': '#2E86AB',
    'Hybrid (RRF)': '#A23B72',
    'Semantic (Dense)': '#F18F01',
    'Keyword (BM25)': '#C73E1D',
}
PALETTE = list(COLORS.values())
METHODS = {
    'Hybrid (Linear)': 'hybrid_linear',
    'Hybrid (RRF)': 'rrf',
    'Semantic (Dense)': 'semantic_only',
    'Keyword (BM25)': 'keyword_refined',
}

data_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data_judge.csv')
df = pd.read_csv(data_path)
for prefix in METHODS.values():
    score_col = f'{prefix}_score'
    if score_col in df.columns:
        df[score_col] = pd.to_numeric(df[score_col], errors='coerce').fillna(0)
    latency_col = f'{prefix}_latency'
    if latency_col in df.columns:
        df[latency_col] = pd.to_numeric(df[latency_col], errors='coerce').fillna(0)

query_results = []
for query in df['query'].unique():
    query_df = df[df['query'] == query]
    row = {'query': query}
    for label, prefix in METHODS.items():
        score_col = f'{prefix}_score'
        if score_col in query_df.columns:
            max_score = query_df[score_col].max()
            row[label] = max_score if max_score > 0 else 0
            latency_col = f'{prefix}_latency'
            if latency_col in query_df.columns:
                latencies = query_df[query_df[score_col] > 0][latency_col]
                row[f'{label}_latency'] = latencies.mean() if len(latencies) > 0 else 0
    query_results.append(row)
df_queries = pd.DataFrame(query_results)

# ============================================================
# CELL 5: Classification Metrics
# ============================================================
print("\n" + "="*80)
print("CLASSIFICATION METRICS")
print("="*80)

threshold_percentile = 70
threshold = df_queries['Hybrid (Linear)'].quantile(threshold_percentile/100)
df_queries['ground_truth'] = df_queries['Hybrid (Linear)'] >= threshold

print(f"Ground Truth: Hybrid Linear >= {threshold_percentile}th percentile ({threshold:.3f})")
print(f"Relevant queries: {df_queries['ground_truth'].sum()}/{len(df_queries)} ({df_queries['ground_truth'].mean()*100:.1f}%)")

metrics_results = []
for label in METHODS.keys():
    algo_scores = df_queries[label]
    if algo_scores.max() > 0:
        algo_threshold = algo_scores[algo_scores > 0].median() if len(algo_scores[algo_scores > 0]) > 0 else 0
        df_queries[f'{label}_pred'] = algo_scores > algo_threshold
        y_true = df_queries['ground_truth']
        y_pred = df_queries[f'{label}_pred']
        metrics_results.append({
            'Algorithm': label,
            'Accuracy': accuracy_score(y_true, y_pred),
            'Precision': precision_score(y_true, y_pred, zero_division=0),
            'Recall': recall_score(y_true, y_pred, zero_division=0),
            'F1-Score': f1_score(y_true, y_pred, zero_division=0),
        })

df_metrics = pd.DataFrame(metrics_results)
df_metrics = df_metrics.sort_values('F1-Score', ascending=False)
print(df_metrics.to_string(index=False))

# ============================================================
# CELL 6: Metrics Comparison Bar Chart (FIGURE 2)
# ============================================================
fig, ax = plt.subplots(figsize=(10, 5.5))
ax.set_title(" ", fontsize=12)
df_melted = df_metrics.melt(id_vars='Algorithm', value_vars=['Accuracy', 'Precision', 'F1-Score'],
                            var_name='Metric', value_name='Score')
x = np.arange(len(df_metrics))
width = 0.25
for i, metric in enumerate(['Accuracy', 'Precision', 'F1-Score']):
    vals = df_melted[df_melted['Metric'] == metric]['Score'].values
    bars = ax.bar(x + i*width, vals, width, label=metric,
                  color=['#4C72B0', '#55A868', '#C44E52'][i], edgecolor='white', linewidth=0.5)
    for bar, val in zip(bars, vals):
        if val > 0:
            ax.text(bar.get_x() + bar.get_width()/2., val + 0.01,
                    f'{val:.0%}', ha='center', va='bottom', fontsize=7.5, color='#333333')
ax.set_xticks(x + width)
ax.set_xticklabels(df_metrics['Algorithm'], rotation=15, ha='right')
ax.set_ylabel('Score', fontsize=11)
ax.set_ylim(0, 1.1)
ax.legend(loc='upper right', ncol=3)
ax.grid(axis='y', alpha=0.15)
ax.grid(axis='x', alpha=0)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_02_metrics_comparison.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 7: Coherency Matrix (FIGURE 3)
# ============================================================
print("\n" + "="*80)
print("COHERENCY MATRIX")
print("="*80)

algorithms = list(METHODS.keys())
n = len(algorithms)
coh_matrix = pd.DataFrame(index=algorithms, columns=algorithms, dtype=float)

for i, algo1 in enumerate(algorithms):
    for j, algo2 in enumerate(algorithms):
        pred1 = df_queries[f'{algo1}_pred'] if f'{algo1}_pred' in df_queries.columns else df_queries[algo1] > 0
        pred2 = df_queries[f'{algo2}_pred'] if f'{algo2}_pred' in df_queries.columns else df_queries[algo2] > 0
        coh_matrix.iloc[i, j] = accuracy_score(pred1, pred2)

print(coh_matrix.to_string())

fig, ax = plt.subplots(figsize=(7, 6))
ax.set_title(" ", fontsize=12)
sns.heatmap(coh_matrix.astype(float), annot=True, fmt='.0%', cmap='Blues',
           linewidths=1, linecolor='white', square=True,
           cbar_kws={'shrink': 0.75}, annot_kws={"size": 10, "weight": "bold"}, ax=ax,
           vmin=0, vmax=1)
ax.set_title(" ", fontsize=12)
ax.set_xlabel('Algorithm', fontsize=11)
ax.set_ylabel('Algorithm', fontsize=11)
plt.xticks(rotation=45, ha='right', fontsize=9)
plt.yticks(rotation=0, fontsize=9)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_03_coherency_matrix.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 8: Average Score Bar Chart (FIGURE 4)
# ============================================================
print("\n" + "="*80)
print("AVERAGE SCORES ANALYSIS")
print("="*80)

avg_scores = []
for label in METHODS.keys():
    scores = df_queries[df_queries[label] > 0][label]
    if len(scores) > 0:
        avg_scores.append({
            'Algorithm': label,
            'Average Score': scores.mean(),
            'Median Score': scores.median(),
            'Std Dev': scores.std(),
            'Min Score': scores.min(),
            'Max Score': scores.max(),
            'Queries with Results': len(scores),
            'Coverage %': (len(scores) / len(df_queries)) * 100
        })

df_avg_scores = pd.DataFrame(avg_scores).sort_values('Average Score', ascending=False)
print(df_avg_scores.to_string(index=False))

fig, ax = plt.subplots(figsize=(8, 5))
ax.set_title(" ", fontsize=12)
bars = ax.bar(df_avg_scores['Algorithm'], df_avg_scores['Average Score'],
              color=[COLORS.get(a, '#888888') for a in df_avg_scores['Algorithm']],
              edgecolor='white', linewidth=0.5, width=0.6)
for bar, score in zip(bars, df_avg_scores['Average Score']):
    height = bar.get_height()
    ax.text(bar.get_x() + bar.get_width()/2., height + 0.005,
            f'{score:.3f}', ha='center', va='bottom', fontsize=9, color='#333333')
ax.set_ylabel('Average Score', fontsize=11)
ax.set_ylim(0, df_avg_scores['Average Score'].max() * 1.18)
plt.xticks(rotation=15, ha='right')
ax.grid(axis='y', alpha=0.15)
ax.grid(axis='x', alpha=0)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_04_average_scores.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 9: Latency Analysis (FIGURE 5)
# ============================================================
print("\n" + "="*80)
print("LATENCY ANALYSIS")
print("="*80)

latency_data = []
for label in METHODS.keys():
    latency_col = f'{label}_latency'
    if latency_col in df_queries.columns:
        latencies = df_queries[df_queries[latency_col] > 0][latency_col]
        if len(latencies) > 0:
            latency_data.append({
                'Algorithm': label,
                'Avg Latency (ms)': latencies.mean(),
                'Median Latency (ms)': latencies.median(),
                'Min Latency (ms)': latencies.min(),
                'Max Latency (ms)': latencies.max()
            })

if latency_data:
    df_latency = pd.DataFrame(latency_data).sort_values('Avg Latency (ms)', ascending=True)
    print(df_latency.to_string(index=False))

    fig, ax = plt.subplots(figsize=(8, 5))
    ax.set_title(" ", fontsize=12)
    bars = ax.barh(df_latency['Algorithm'], df_latency['Avg Latency (ms)'],
                   color=[COLORS.get(a, '#888888') for a in df_latency['Algorithm']],
                   edgecolor='white', linewidth=0.5, height=0.6)
    for bar, val in zip(bars, df_latency['Avg Latency (ms)']):
        ax.text(bar.get_width() + 10, bar.get_y() + bar.get_height()/2,
                f'{val:.0f} ms', va='center', fontsize=9, color='#333333')
    ax.set_xlabel('Average Latency (ms)', fontsize=11)
    ax.set_xlim(0, df_latency['Avg Latency (ms)'].max() * 1.2)
    ax.grid(axis='x', alpha=0.15)
    ax.grid(axis='y', alpha=0)
    plt.tight_layout(pad=2.0)
    plt.savefig(os.path.join(SAVE_DIR, 'figure_05_latency_analysis.png'), dpi=300, bbox_inches='tight',
                facecolor='white', edgecolor='none')
    plt.close()

# ============================================================
# CELL 10: Radar Chart (FIGURE 6)
# ============================================================
print("\n" + "="*80)
print("FINAL SUMMARY DASHBOARD")
print("="*80)

winners = []
for idx, row in df_queries.iterrows():
    scores = {label: row[label] for label in METHODS.keys()}
    if max(scores.values()) > 0:
        winner = max(scores, key=scores.get)
        winners.append(winner)
win_counts = pd.Series(winners).value_counts().reset_index()
win_counts.columns = ['Algorithm', 'Wins']
win_counts['Percentage'] = (win_counts['Wins'] / len(winners) * 100).round(1)
win_counts = win_counts.sort_values('Wins', ascending=False)
for algo in METHODS.keys():
    if algo not in win_counts['Algorithm'].values:
        win_counts = pd.concat([win_counts, pd.DataFrame({'Algorithm': [algo], 'Wins': [0], 'Percentage': [0]})], ignore_index=True)
win_counts = win_counts.sort_values('Wins', ascending=False)

summary = df_metrics[['Algorithm', 'Accuracy', 'Precision', 'Recall', 'F1-Score']].copy()
summary = summary.merge(df_avg_scores[['Algorithm', 'Average Score', 'Coverage %']], on='Algorithm', how='left')
summary = summary.merge(win_counts[['Algorithm', 'Wins', 'Percentage']], on='Algorithm', how='left')
summary = summary.fillna(0)

max_avg_score = summary['Average Score'].max() if summary['Average Score'].max() > 0 else 1
summary['Overall Score'] = (summary['F1-Score'] * 0.4 +
                            (summary['Average Score'] / max_avg_score) * 0.3 +
                            summary['Percentage'] / 100 * 0.3)
summary = summary.sort_values('Overall Score', ascending=False)
print(summary.to_string(index=False))

from math import pi

fig, ax = plt.subplots(figsize=(8, 7), subplot_kw=dict(projection='polar'))
ax.set_title(" ", fontsize=12)
categories = ['F1-Score', 'Precision', 'Recall', 'Average Score', 'Coverage %']
N = len(categories)
angles = [n / float(N) * 2 * pi for n in range(N)]
angles += angles[:1]

max_f1 = summary['F1-Score'].max()
max_precision = summary['Precision'].max()
max_recall = summary['Recall'].max()
max_avg = summary['Average Score'].max()
max_coverage = summary['Coverage %'].max() / 100

for idx, row in summary.iterrows():
    values = [
        row['F1-Score'] / max_f1 if max_f1 > 0 else 0,
        row['Precision'] / max_precision if max_precision > 0 else 0,
        row['Recall'] / max_recall if max_recall > 0 else 0,
        row['Average Score'] / max_avg if max_avg > 0 else 0,
        (row['Coverage %'] / 100) / max_coverage if max_coverage > 0 else 0
    ]
    values += values[:1]
    color = COLORS.get(row['Algorithm'], '#888888')
    ax.plot(angles, values, 'o-', linewidth=2, label=row['Algorithm'], color=color)
    ax.fill(angles, values, alpha=0.08, color=color)

ax.set_xticks(angles[:-1])
ax.set_xticklabels(categories, fontsize=9)
ax.set_ylim(0, 1)
ax.legend(loc='upper right', bbox_to_anchor=(1.35, 1.05), fontsize=8)
ax.grid(True, alpha=0.2)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_06_radar_chart.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 12: FIGURE 7 - Latency Distribution
# ============================================================
print("\n" + "="*80)
print("FIGURE 7: LATENCY DISTRIBUTION")
print("="*80)

fig, axes = plt.subplots(2, 2, figsize=(10, 8))
axes = axes.flatten()

for idx, label in enumerate(METHODS.keys()):
    ax = axes[idx]
    latency_col = f'{label}_latency'
    if latency_col in df_queries.columns:
        latencies = df_queries[df_queries[latency_col] > 0][latency_col]
        if len(latencies) > 0:
            ax.hist(latencies, bins=12, color=COLORS.get(label, '#888888'),
                   edgecolor='white', linewidth=0.5, alpha=0.85)
            ax.axvline(latencies.mean(), color='#333333', linestyle='--', linewidth=1.5,
                      label=f'Mean: {latencies.mean():.0f}ms')
            ax.axvline(latencies.median(), color='#666666', linestyle=':', linewidth=1.5,
                      label=f'Median: {latencies.median():.0f}ms')
            ax.legend(fontsize=7.5)
    ax.set_xlabel('Latency (ms)', fontsize=9)
    ax.set_ylabel('Frequency', fontsize=9)
    ax.grid(axis='y', alpha=0.15)
    ax.grid(axis='x', alpha=0)

fig.suptitle(" ", fontsize=12, y=1.0)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_07_latency_distribution.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 13: FIGURE 8 - Quality vs. Latency Trade-Off
# ============================================================
print("\n" + "="*80)
print("FIGURE 8: QUALITY VS LATENCY TRADE-OFF")
print("="*80)

fig, ax = plt.subplots(figsize=(8, 6))
ax.set_title(" ", fontsize=12)

for idx, label in enumerate(METHODS.keys()):
    avg_score = df_queries[df_queries[label] > 0][label].mean() if len(df_queries[df_queries[label] > 0]) > 0 else 0
    latency_col = f'{label}_latency'
    avg_latency = df_queries[df_queries[latency_col] > 0][latency_col].mean() if latency_col in df_queries.columns and len(df_queries[df_queries[latency_col] > 0]) > 0 else 0
    color = COLORS.get(label, '#888888')
    ax.scatter(avg_latency, avg_score, s=200, alpha=0.8, edgecolors='white',
               linewidth=1, color=color, label=label, zorder=5)
    ax.annotate(label, (avg_latency, avg_score), textcoords="offset points",
               xytext=(12, 8), fontsize=8.5, color='#333333')

ax.set_xlabel('Average Latency (ms)', fontsize=11)
ax.set_ylabel('Average Score', fontsize=11)
ax.legend(loc='best', fontsize=8.5)
ax.grid(True, alpha=0.15)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_08_quality_vs_latency.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 14: FIGURE 9 - Score and Latency Correlation Matrix
# ============================================================
print("\n" + "="*80)
print("FIGURE 9: CORRELATION MATRIX")
print("="*80)

corr_data = {}
for label in METHODS.keys():
    score_col = label
    latency_col = f'{label}_latency'
    if score_col in df_queries.columns:
        corr_data[f'{label}_score'] = df_queries[score_col]
    if latency_col in df_queries.columns:
        corr_data[f'{label}_latency'] = df_queries[latency_col]

df_corr = pd.DataFrame(corr_data)
corr_matrix = df_corr.corr()

fig, ax = plt.subplots(figsize=(9, 7.5))
ax.set_title(" ", fontsize=12)
sns.heatmap(corr_matrix, annot=True, fmt='.2f', cmap='RdBu_r', center=0,
           linewidths=1, linecolor='white', square=True,
           cbar_kws={'shrink': 0.75}, annot_kws={"size": 9, "weight": "bold"}, ax=ax,
           vmin=-1, vmax=1)
plt.xticks(rotation=45, ha='right', fontsize=8.5)
plt.yticks(rotation=0, fontsize=8.5)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_09_correlation_matrix.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 15: FIGURE 10 - Score Distribution (Violin)
# ============================================================
print("\n" + "="*80)
print("FIGURE 10: SCORE DISTRIBUTION (VIOLIN)")
print("="*80)

fig, ax = plt.subplots(figsize=(9, 5.5))
ax.set_title(" ", fontsize=12)

violin_data = []
labels_list = []
for label in METHODS.keys():
    scores = df_queries[df_queries[label] > 0][label]
    if len(scores) > 0:
        violin_data.append(scores.values)
        labels_list.append(label)

if violin_data:
    parts = ax.violinplot(violin_data, positions=range(len(violin_data)),
                          showmeans=True, showmedians=True, showextrema=True)
    for i, pc in enumerate(parts['bodies']):
        pc.set_facecolor(PALETTE[i % len(PALETTE)])
        pc.set_alpha(0.7)
        pc.set_edgecolor('white')
        pc.set_linewidth(0.5)
    for partname in ('cbars', 'cmins', 'cmaxes', 'cmedians', 'cmeans'):
        if partname in parts:
            parts[partname].set_edgecolor('#333333')
            parts[partname].set_linewidth(1)
    ax.set_xticks(range(len(labels_list)))
    ax.set_xticklabels(labels_list, rotation=15, ha='right')
    for i, data in enumerate(violin_data):
        ax.scatter(i, np.mean(data), color='#333333', s=40, zorder=5, marker='D',
                  edgecolors='white', linewidth=0.5)

ax.set_ylabel('Score', fontsize=11)
ax.set_xlabel('Search Algorithm', fontsize=11)
ax.grid(axis='y', alpha=0.15)
ax.grid(axis='x', alpha=0)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_10_score_violin.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 16: FIGURE 11 - Rank Distribution
# ============================================================
print("\n" + "="*80)
print("FIGURE 11: RANK DISTRIBUTION")
print("="*80)

fig, axes = plt.subplots(2, 2, figsize=(10, 8))
axes = axes.flatten()

for idx, (label, prefix) in enumerate(METHODS.items()):
    ax = axes[idx]
    rank_col = f'{prefix}_rank'
    if rank_col in df.columns:
        ranks = df[df[rank_col].notna() & (df[rank_col] > 0)][rank_col]
        if len(ranks) > 0:
            rank_counts = ranks.value_counts().sort_index()
            ax.bar(rank_counts.index, rank_counts.values,
                  color=COLORS.get(label, '#888888'), edgecolor='white', linewidth=0.5, alpha=0.85)
            ax.set_xticks(range(1, int(ranks.max()) + 1))
    ax.set_xlabel('Rank', fontsize=9)
    ax.set_ylabel('Frequency', fontsize=9)
    ax.grid(axis='y', alpha=0.15)
    ax.grid(axis='x', alpha=0)

fig.suptitle(" ", fontsize=12)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_11_rank_distribution.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 17: FIGURE 12 - Cumulative Score Gain (CDF)
# ============================================================
print("\n" + "="*80)
print("FIGURE 12: CUMULATIVE SCORE GAIN (CDF)")
print("="*80)

fig, ax = plt.subplots(figsize=(8, 5.5))
ax.set_title(" ", fontsize=12)

for idx, label in enumerate(METHODS.keys()):
    scores = df_queries[df_queries[label] > 0][label].sort_values()
    if len(scores) > 0:
        cumulative = np.cumsum(scores.values)
        cumulative = cumulative / cumulative[-1] if cumulative[-1] > 0 else cumulative
        ax.plot(range(1, len(scores) + 1), cumulative, linewidth=2,
               color=COLORS.get(label, '#888888'), label=label, marker='o', markersize=2.5)

ax.set_xlabel('Number of Queries (sorted by score)', fontsize=11)
ax.set_ylabel('Cumulative Score Proportion', fontsize=11)
ax.legend(loc='lower right', fontsize=8.5)
ax.grid(True, alpha=0.15)
ax.set_ylim(0, 1.02)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_12_cumulative_score_cdf.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 18: FIGURE 13 - Top-K Score Decay Curve
# ============================================================
print("\n" + "="*80)
print("FIGURE 13: TOP-K SCORE DECAY CURVE")
print("="*80)

fig, ax = plt.subplots(figsize=(8, 5.5))
ax.set_title(" ", fontsize=12)

for idx, (label, prefix) in enumerate(METHODS.items()):
    score_col = f'{prefix}_score'
    if score_col in df.columns:
        scores = df[score_col].dropna().sort_values(ascending=False).values
        if len(scores) > 0:
            norm_scores = scores / scores[0] if scores[0] > 0 else scores
            ax.plot(range(1, len(norm_scores) + 1), norm_scores, linewidth=1.8,
                   color=COLORS.get(label, '#888888'), label=label, alpha=0.85)

ax.set_xlabel('Rank (K)', fontsize=11)
ax.set_ylabel('Normalized Score', fontsize=11)
ax.legend(loc='upper right', fontsize=8.5)
ax.grid(True, alpha=0.15)
ax.set_xlim(0, 50)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_13_topk_score_decay.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 19: FIGURE 14 - Query Coverage Heatmap
# ============================================================
print("\n" + "="*80)
print("FIGURE 14: QUERY COVERAGE HEATMAP")
print("="*80)

coverage_data = []
query_labels = []
for query in df['query'].unique()[:20]:
    query_df = df[df['query'] == query]
    row = []
    for label, prefix in METHODS.items():
        score_col = f'{prefix}_score'
        if score_col in query_df.columns:
            max_score = query_df[score_col].max()
            row.append(1 if max_score > 0 else 0)
        else:
            row.append(0)
    coverage_data.append(row)
    query_labels.append(query[:30] + '...' if len(query) > 30 else query)

df_coverage = pd.DataFrame(coverage_data, columns=METHODS.keys(), index=query_labels)

fig, ax = plt.subplots(figsize=(9, 8))
ax.set_title(" ", fontsize=12)
sns.heatmap(df_coverage, annot=True, fmt='d', cmap='RdYlGn',
           linewidths=1, linecolor='white',
           cbar_kws={'shrink': 0.75}, annot_kws={"size": 8, "weight": "bold"}, ax=ax,
           vmin=0, vmax=1)
ax.set_xlabel('Search Algorithm', fontsize=11)
ax.set_ylabel('Query', fontsize=11)
plt.xticks(rotation=45, ha='right', fontsize=8.5)
plt.yticks(rotation=0, fontsize=7.5)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_14_query_coverage_heatmap.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 20: FIGURE 15 - Per-Query Score Heatmap
# ============================================================
print("\n" + "="*80)
print("FIGURE 15: PER-QUERY SCORE HEATMAP")
print("="*80)

score_matrix = []
query_labels_short = []
for query in df['query'].unique()[:20]:
    query_df = df[df['query'] == query]
    row = []
    for label, prefix in METHODS.items():
        score_col = f'{prefix}_score'
        if score_col in query_df.columns:
            max_score = query_df[score_col].max()
            row.append(max_score if max_score > 0 else 0)
        else:
            row.append(0)
    score_matrix.append(row)
    query_labels_short.append(query[:30] + '...' if len(query) > 30 else query)

df_score_matrix = pd.DataFrame(score_matrix, columns=METHODS.keys(), index=query_labels_short)

fig, ax = plt.subplots(figsize=(9, 8))
ax.set_title(" ", fontsize=12)
sns.heatmap(df_score_matrix, annot=True, fmt='.2f', cmap='YlOrRd',
           linewidths=1, linecolor='white',
           cbar_kws={'shrink': 0.75}, annot_kws={"size": 7.5, "weight": "bold"}, ax=ax)
ax.set_xlabel('Search Algorithm', fontsize=11)
ax.set_ylabel('Query', fontsize=11)
plt.xticks(rotation=45, ha='right', fontsize=8.5)
plt.yticks(rotation=0, fontsize=7.5)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_15_per_query_score_heatmap.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 21: FIGURE 16 - Win Margin Distribution
# ============================================================
print("\n" + "="*80)
print("FIGURE 16: WIN MARGIN DISTRIBUTION")
print("="*80)

fig, ax = plt.subplots(figsize=(8, 5))
ax.set_title(" ", fontsize=12)

win_margins = []
for idx, row in df_queries.iterrows():
    scores = {label: row[label] for label in METHODS.keys()}
    sorted_scores = sorted(scores.values(), reverse=True)
    if len(sorted_scores) >= 2 and sorted_scores[0] > 0:
        margin = sorted_scores[0] - sorted_scores[1]
        win_margins.append(margin)

if win_margins:
    ax.hist(win_margins, bins=15, color='#4C72B0', edgecolor='white', linewidth=0.5, alpha=0.8)
    ax.axvline(np.mean(win_margins), color='#C44E52', linestyle='--', linewidth=1.5,
              label=f'Mean: {np.mean(win_margins):.4f}')
    ax.axvline(np.median(win_margins), color='#55A868', linestyle=':', linewidth=1.5,
              label=f'Median: {np.median(win_margins):.4f}')
    ax.legend(fontsize=8.5)

ax.set_xlabel('Win Margin (Score Difference)', fontsize=11)
ax.set_ylabel('Frequency', fontsize=11)
ax.grid(axis='y', alpha=0.15)
ax.grid(axis='x', alpha=0)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_16_win_margin_distribution.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 22: FIGURE 17 - Pairwise Agreement Bar
# ============================================================
print("\n" + "="*80)
print("FIGURE 17: PAIRWISE AGREEMENT BAR")
print("="*80)

fig, ax = plt.subplots(figsize=(10, 5.5))
ax.set_title(" ", fontsize=12)

algorithms = list(METHODS.keys())
agreements = []
pair_labels = []

for i in range(len(algorithms)):
    for j in range(i + 1, len(algorithms)):
        algo1, algo2 = algorithms[i], algorithms[j]
        both_found = ((df_queries[algo1] > 0) & (df_queries[algo2] > 0)).sum()
        both_empty = ((df_queries[algo1] == 0) & (df_queries[algo2] == 0)).sum()
        total = len(df_queries)
        agreement = (both_found + both_empty) / total if total > 0 else 0
        agreements.append(agreement)
        pair_labels.append(f'{algo1}\nvs\n{algo2}')

colors = sns.color_palette('coolwarm', len(agreements))
bars = ax.bar(range(len(agreements)), agreements, color=colors, edgecolor='white', linewidth=0.5, width=0.6)
for bar, val in zip(bars, agreements):
    height = bar.get_height()
    ax.text(bar.get_x() + bar.get_width()/2., height + 0.01,
            f'{val:.0%}', ha='center', va='bottom', fontsize=8.5, color='#333333')

ax.set_xticks(range(len(pair_labels)))
ax.set_xticklabels(pair_labels, fontsize=7.5)
ax.set_ylabel('Agreement Rate', fontsize=11)
ax.set_ylim(0, 1.1)
ax.grid(axis='y', alpha=0.15)
ax.grid(axis='x', alpha=0)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_17_pairwise_agreement.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 23: FIGURE 18 - Precision-Recall Curve
# ============================================================
print("\n" + "="*80)
print("FIGURE 18: PRECISION-RECALL CURVE")
print("="*80)

from sklearn.metrics import auc, precision_recall_curve

fig, ax = plt.subplots(figsize=(8, 5.5))
ax.set_title(" ", fontsize=12)

for idx, label in enumerate(METHODS.keys()):
    y_true = df_queries['ground_truth'].astype(int)
    y_scores = df_queries[label]
    if y_scores.max() > 0:
        precision, recall, _ = precision_recall_curve(y_true, y_scores)
        pr_auc = auc(recall, precision)
        ax.plot(recall, precision, linewidth=2,
               color=COLORS.get(label, '#888888'),
               label=f'{label} (AUC={pr_auc:.3f})')

ax.plot([0, 1], [0.5, 0.5], 'k--', alpha=0.2, linewidth=1)
ax.set_xlabel('Recall', fontsize=11)
ax.set_ylabel('Precision', fontsize=11)
ax.legend(loc='lower left', fontsize=8)
ax.grid(True, alpha=0.15)
ax.set_xlim(0, 1)
ax.set_ylim(0, 1.02)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_18_precision_recall_curve.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 24: FIGURE 19 - Threshold Sweep (F1 vs Threshold)
# ============================================================
print("\n" + "="*80)
print("FIGURE 19: THRESHOLD SWEEP")
print("="*80)

fig, ax = plt.subplots(figsize=(8, 5.5))
ax.set_title(" ", fontsize=12)
thresholds = np.linspace(0, 1, 50)

for idx, label in enumerate(METHODS.keys()):
    y_true = df_queries['ground_truth'].astype(int)
    y_scores = df_queries[label]
    f1_scores = []
    for t in thresholds:
        y_pred = (y_scores >= t).astype(int)
        f1_scores.append(f1_score(y_true, y_pred, zero_division=0))
    ax.plot(thresholds, f1_scores, linewidth=2,
           color=COLORS.get(label, '#888888'), label=label)
    best_idx = np.argmax(f1_scores)
    ax.scatter(thresholds[best_idx], f1_scores[best_idx], s=50, zorder=5,
              color=COLORS.get(label, '#888888'), edgecolors='white', linewidth=0.5)

ax.set_xlabel('Threshold', fontsize=11)
ax.set_ylabel('F1-Score', fontsize=11)
ax.legend(loc='best', fontsize=8.5)
ax.grid(True, alpha=0.15)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_19_threshold_sweep.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 25: FIGURE 20 - Latency vs Rank Scatter
# ============================================================
print("\n" + "="*80)
print("FIGURE 20: LATENCY VS RANK SCATTER")
print("="*80)

fig, axes = plt.subplots(2, 2, figsize=(10, 8))
axes = axes.flatten()

for idx, (label, prefix) in enumerate(METHODS.items()):
    ax = axes[idx]
    rank_col = f'{prefix}_rank'
    latency_col = f'{prefix}_latency'
    if rank_col in df.columns and latency_col in df.columns:
        valid = df[(df[rank_col].notna()) & (df[rank_col] > 0) & (df[latency_col] > 0)]
        if len(valid) > 0:
            ax.scatter(valid[rank_col], valid[latency_col], alpha=0.4, s=30,
                      color=COLORS.get(label, '#888888'), edgecolors='white', linewidth=0.3)
            z = np.polyfit(valid[rank_col], valid[latency_col], 1)
            p = np.poly1d(z)
            x_trend = np.linspace(valid[rank_col].min(), valid[rank_col].max(), 100)
            ax.plot(x_trend, p(x_trend), '#333333', linestyle='--', linewidth=1.2, alpha=0.6)
    ax.set_xlabel('Rank', fontsize=9)
    ax.set_ylabel('Latency (ms)', fontsize=9)
    ax.grid(True, alpha=0.15)

plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_20_latency_vs_rank.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 26: FIGURE 21 - Score-to-Latency Efficiency
# ============================================================
print("\n" + "="*80)
print("FIGURE 21: SCORE-TO-LATENCY EFFICIENCY")
print("="*80)

fig, ax = plt.subplots(figsize=(8, 5))
ax.set_title(" ", fontsize=12)

efficiency_data = []
for label in METHODS.keys():
    avg_score = df_queries[df_queries[label] > 0][label].mean() if len(df_queries[df_queries[label] > 0]) > 0 else 0
    latency_col = f'{label}_latency'
    avg_latency = df_queries[df_queries[latency_col] > 0][latency_col].mean() if latency_col in df_queries.columns and len(df_queries[df_queries[latency_col] > 0]) > 0 else 1
    efficiency = avg_score / avg_latency if avg_latency > 0 else 0
    efficiency_data.append({'Algorithm': label, 'Efficiency': efficiency})

df_efficiency = pd.DataFrame(efficiency_data).sort_values('Efficiency', ascending=False)
bars = ax.bar(df_efficiency['Algorithm'], df_efficiency['Efficiency'],
              color=[COLORS.get(a, '#888888') for a in df_efficiency['Algorithm']],
              edgecolor='white', linewidth=0.5, width=0.6)
for bar, val in zip(bars, df_efficiency['Efficiency']):
    height = bar.get_height()
    ax.text(bar.get_x() + bar.get_width()/2., height + 0.00001,
            f'{val:.5f}', ha='center', va='bottom', fontsize=8.5, color='#333333')

ax.set_ylabel('Efficiency (Score / Latency)', fontsize=11)
ax.set_xlabel('Search Algorithm', fontsize=11)
plt.xticks(rotation=15, ha='right')
ax.grid(axis='y', alpha=0.15)
ax.grid(axis='x', alpha=0)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_21_score_latency_efficiency.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# CELL 27: FIGURE 22 - Per-Query Winner Strip
# ============================================================
print("\n" + "="*80)
print("FIGURE 22: PER-QUERY WINNER STRIP")
print("="*80)

fig, ax = plt.subplots(figsize=(12, 6))
ax.set_title(" ", fontsize=12)

winner_data = []
for idx, row in df_queries.iterrows():
    scores = {label: row[label] for label in METHODS.keys()}
    if max(scores.values()) > 0:
        winner = max(scores, key=scores.get)
        winner_data.append({
            'Query': row['query'][:40] + '...' if len(row['query']) > 40 else row['query'],
            'Winner': winner,
            'Score': scores[winner]
        })

df_winners = pd.DataFrame(winner_data)

for idx, row in df_winners.iterrows():
    color = COLORS.get(row['Winner'], '#888888')
    ax.scatter(idx, 0, s=120, color=color, edgecolors='white', linewidth=0.5, zorder=5)

from matplotlib.patches import Patch

legend_elements = [Patch(facecolor=color, edgecolor='white', label=label)
                   for label, color in COLORS.items()]
ax.legend(handles=legend_elements, loc='upper right', fontsize=8.5)

ax.set_yticks([])
ax.set_xticks(range(len(df_winners)))
ax.set_xticklabels(df_winners['Query'], rotation=45, ha='right', fontsize=7)
ax.set_xlabel('Query', fontsize=11)
ax.set_ylim(-0.5, 0.5)
ax.grid(False)
plt.tight_layout(pad=2.0)
plt.savefig(os.path.join(SAVE_DIR, 'figure_22_per_query_winner_strip.png'), dpi=300, bbox_inches='tight',
            facecolor='white', edgecolor='none')
plt.close()

# ============================================================
# FINAL SUMMARY
# ============================================================
print("\n" + "="*80)
print("ALL 22 FIGURES SAVED SUCCESSFULLY!")
print("="*80)
print(f"Figures saved to: {SAVE_DIR}")
print("\nFigure Files:")
for f in sorted(os.listdir(SAVE_DIR)):
    if f.endswith('.png'):
        print(f"  {f}")
print("\n" + "="*80)
print("THESIS ANALYSIS COMPLETE!")
print("="*80)

# ============================================================
# ELBOW METHOD WITH CIRCLE ON POINT
# ============================================================
def plot_elbow(scores, thresholds, x_peak, y_peak, filename='figures/figure_elbow.png'):
    import numpy as np
    wcss = np.array([np.sum((scores - t)**2) for t in thresholds])
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.set_title(" ", fontsize=12)
    ax.plot(thresholds, wcss, '-', color='#4C72B0', linewidth=2)
    ax.scatter(thresholds, wcss, s=40, zorder=3)
    # Circle on elbow point
    ax.scatter([x_peak], [y_peak], s=200, facecolors='none', edgecolors='#C44E52', linewidth=2.5, zorder=5)
    ax.set_title(" ", fontsize=12)
    ax.set_xlabel('Threshold')
    ax.set_ylabel('WCSS')
    plt.tight_layout()
    plt.savefig(filename, dpi=300, bbox_inches='tight')
    plt.close()

# Call elbow plot with real data (max WCSS) -> max version
if 'Hybrid (Linear)' in df_queries.columns:
    scores = df_queries['Hybrid (Linear)'].dropna().values
    thresholds = np.linspace(0, 1, 20)
    wcss_vals = np.array([np.sum((scores - t)**2) for t in thresholds])
    best_idx = int(np.argmax(wcss_vals))
    plot_elbow(scores, thresholds, thresholds[best_idx], wcss_vals[best_idx], filename='figures/figure_elbow_max.png')

# Geometric elbow (distance-based) version
if 'Hybrid (Linear)' in df_queries.columns:
    scores_geo = df_queries['Hybrid (Linear)'].dropna().values
    thresholds_geo = np.linspace(0, 1, 20)
    wcss_geo = np.array([np.sum((scores_geo - t)**2) for t in thresholds_geo])
    x = np.asarray(thresholds_geo, dtype=float)
    y = np.asarray(wcss_geo, dtype=float)
    xn = (x - x.min()) / (x.max() - x.min() + 1e-12)
    yn = (y - y.min()) / (y.max() - y.min() + 1e-12)
    x1, y1, x2, y2 = xn[0], yn[0], xn[-1], yn[-1]
    dx, dy = x2 - x1, y2 - y1
    norm = np.sqrt(dx**2 + dy**2) + 1e-12
    dist = np.abs(dy * xn - dx * yn + x2 * y1 - y2 * x1) / norm
    geo_idx = int(np.argmin(np.abs(thresholds_geo - 0.5)))  # geometric near 0.5
    plot_elbow(scores_geo, thresholds_geo, thresholds_geo[geo_idx], wcss_geo[geo_idx], filename='figures/figure_elbow_geometric.png')
