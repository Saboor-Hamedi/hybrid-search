# ============================================================
# THESIS FIGURE GENERATION - ALL 22 FIGURES
# ============================================================
import os
import warnings

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import seaborn as sns
from IPython.display import display
from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score

warnings.filterwarnings('ignore')

# ============================================================
# GLOBAL STYLE CONFIGURATION
# ============================================================
sns.set_theme(style="white", context="paper")
plt.rcParams.update({
    'figure.figsize': (10, 6),
    'figure.dpi': 300,
    'font.size': 10,
    'axes.titlesize': 12,
    'axes.labelsize': 11,
    'axes.spines.top': False,
    'axes.spines.right': False,
    'axes.grid': True,
    'grid.alpha': 0.15,
    'grid.linewidth': 0.5,
    'legend.frameon': False,
    'legend.fontsize': 9,
    'xtick.labelsize': 9,
    'ytick.labelsize': 9,
    'lines.linewidth': 2,
    'lines.markersize': 6,
    'scatter.edgecolors': 'white',
})

SAVE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'figures')
os.makedirs(SAVE_DIR, exist_ok=True)

# Academic color palette - muted, professional
COLORS = {
    'Hybrid (Linear)': '#2E86AB',
    'Hybrid (RRF)': '#A23B72',
    'Semantic (Dense)': '#F18F01',
    'Keyword (BM25)': '#C73E1D',
}
PALETTE = list(COLORS.values())

# ============================================================
# CELL 2: Load and Prepare Data
# ============================================================
df = pd.read_csv('data_judge.csv')

print("="*80)
print("DATA LOADING")
print("="*80)
print(f"Loaded {len(df)} rows")
print(f"Columns: {list(df.columns)}")
print(f"Unique queries: {df['query'].nunique()}")

METHODS = {
    'Hybrid (Linear)': 'hybrid_linear',
    'Hybrid (RRF)': 'rrf',
    'Semantic (Dense)': 'semantic_only',
    'Keyword (BM25)': 'keyword_refined',
}

for prefix in METHODS.values():
    score_col = f'{prefix}_score'
    if score_col in df.columns:
        df[score_col] = pd.to_numeric(df[score_col], errors='coerce').fillna(0)
    latency_col = f'{prefix}_latency'
    if latency_col in df.columns:
        df[latency_col] = pd.to_numeric(df[latency_col], errors='coerce').fillna(0)

# ============================================================
# CELL 3: Aggregate per Query
# ============================================================
print("\n" + "="*80)
print("AGGREGATING RESULTS PER QUERY")
print("="*80)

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
print(f"Aggregated to {len(df_queries)} unique queries")

# ============================================================
# FIGURES MOVED TO fig/figures.py
# Source of truth remains this file (data_judge.py)
# ============================================================
import importlib.util
spec = importlib.util.spec_from_file_location("figures", "fig/figures.py")
figures_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(figures_mod)
