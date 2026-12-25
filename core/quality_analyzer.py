"""
Data Quality Analysis Engine for OpenDataLens
Performs comprehensive quality assessment:
- Missing value profiling & completeness scoring
- Exact and partial duplicate detection
- Smart data type inference (numeric, categorical, datetime, text, constants, ID keys)
- Descriptive statistical summaries (moments, distributions, cardinality)
- Outlier detection via Interquartile Range (IQR) method
- High-cardinality categorical warnings
- Multicollinearity and Target Leakage analysis (|r| > 0.95)
- Actionable, rule-based data quality recommendations
"""

from typing import Dict, Any, List, Optional, Tuple
import pandas as pd
import numpy as np
from scipy.stats import chi2_contingency


def detect_column_types(df: pd.DataFrame) -> Dict[str, List[str]]:
    """
    Intelligently classify DataFrame columns into semantic data categories:
    - numeric: continuous or multi-value numeric columns
    - categorical: string, categorical, boolean, or discrete low-cardinality integers
    - text: high-cardinality natural language text
    - datetime: datetime formatted columns
    - constant: single-value zero-variance columns
    - id_candidate: likely unique record identifiers
    """
    classification = {
        "numeric": [],
        "categorical": [],
        "text": [],
        "datetime": [],
        "constant": [],
        "id_candidate": []
    }

    n_rows = len(df)
    for col in df.columns:
        series = df[col]
        non_null_series = series.dropna()
        n_unique = non_null_series.nunique()

        # 1. Constant Column Check
        if n_unique <= 1:
            classification["constant"].append(col)
            continue

        # 2. Identifier Column Check (exact unique IDs or >=98% unique ID-named columns / sequential integer index)
        is_id_name = any(kw in col.lower() for kw in ["id", "uuid", "guid", "key", "index", "code"])
        non_null_len = max(len(non_null_series), 1)
        uniqueness_ratio = n_unique / non_null_len
        if (n_unique == n_rows and is_id_name) or (is_id_name and n_unique >= 10 and uniqueness_ratio >= 0.98):
            classification["id_candidate"].append(col)
        elif (
            pd.api.types.is_integer_dtype(non_null_series)
            and n_unique == len(non_null_series)
            and n_unique >= 10
            and non_null_series.is_monotonic_increasing
        ):
            diffs = non_null_series.diff().dropna()
            if not diffs.empty and (diffs == 1).all():
                classification["id_candidate"].append(col)

        # 3. Datetime Check
        if pd.api.types.is_datetime64_any_dtype(series):
            classification["datetime"].append(col)
            continue
        elif pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
            sample = non_null_series.head(20).astype(str)
            try:
                parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
                if parsed.notna().sum() / max(len(sample), 1) > 0.8:
                    classification["datetime"].append(col)
                    continue
            except Exception:
                pass

        # 4. Numeric vs Categorical
        if pd.api.types.is_numeric_dtype(series):
            if pd.api.types.is_bool_dtype(series) or n_unique == 2:
                classification["categorical"].append(col)
            elif pd.api.types.is_integer_dtype(series) and n_unique <= 10 and n_rows > 50:
                classification["categorical"].append(col)
            else:
                classification["numeric"].append(col)
        else:
            if n_unique > 0:
                avg_len = non_null_series.astype(str).str.len().mean()
                if avg_len > 40 and (n_unique / max(len(non_null_series), 1)) > 0.6:
                    classification["text"].append(col)
                else:
                    classification["categorical"].append(col)
            else:
                classification["categorical"].append(col)

    return classification


def detect_outliers_iqr(df: pd.DataFrame, numeric_cols: List[str]) -> Dict[str, Dict[str, Any]]:
    """
    Detect numerical outliers using the robust Interquartile Range (IQR) technique.
    Outlier: x < Q1 - 1.5*IQR or x > Q3 + 1.5*IQR.
    """
    outlier_summary = {}
    n_rows = len(df)

    for col in numeric_cols:
        series = pd.to_numeric(df[col], errors="coerce")
        series = series[np.isfinite(series)]
        if len(series) < 8:
            continue

        q25 = float(series.quantile(0.25))
        q75 = float(series.quantile(0.75))
        iqr = q75 - q25

        if iqr == 0:
            std_val = float(series.std()) if len(series) > 1 else 0.0
            if std_val > 0:
                mean_val = float(series.mean())
                lower_bound = round(mean_val - 3 * std_val, 4)
                upper_bound = round(mean_val + 3 * std_val, 4)
            else:
                continue
        else:
            lower_bound = round(q25 - 1.5 * iqr, 4)
            upper_bound = round(q75 + 1.5 * iqr, 4)

        outlier_mask = (series < lower_bound) | (series > upper_bound)
        count = int(outlier_mask.sum())
        pct = round(float((count / max(len(series), 1)) * 100.0), 2)

        outlier_summary[col] = {
            "outlier_count": count,
            "outlier_pct": pct,
            "lower_bound": lower_bound,
            "upper_bound": upper_bound,
            "q25": round(q25, 4),
            "q75": round(q75, 4),
            "iqr": round(iqr, 4)
        }

    return outlier_summary


def detect_high_cardinality(df: pd.DataFrame, categorical_cols: List[str]) -> Dict[str, Dict[str, Any]]:
    """
    Identify categorical columns with high cardinality (>50 unique values or unique ratio > 0.4)
    that risk dimensional explosion in One-Hot Encoding.
    """
    high_card_summary = {}
    n_rows = len(df)

    for col in categorical_cols:
        series = df[col].dropna()
        n_unique = int(series.nunique())
        ratio = round(float(n_unique / max(len(series), 1)), 4)

        if n_unique > 50 or (n_unique > 20 and ratio > 0.4 and n_rows > 50):
            high_card_summary[col] = {
                "unique_count": n_unique,
                "uniqueness_ratio": ratio,
                "risk": "high" if n_unique > 50 else "moderate"
            }

    return high_card_summary


def compute_correlations_and_leakage(
    df: pd.DataFrame,
    numeric_cols: List[str],
    target_col: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Calculate pairwise Pearson & Spearman correlation matrices and identify:
    - Extreme pairwise linear correlations (|r| >= 0.90) & potential target leakage (|r| >= 0.95)
    - Non-linear monotonic divergence (|Spearman - Pearson| >= 0.20)
    Note: Correlation measures association only and never implies causation.
    """
    if len(numeric_cols) < 2:
        return None, None, [], []

    num_df = df[numeric_cols].apply(pd.to_numeric, errors="coerce")
    if len(num_df.dropna(how="all")) < 5:
        return None, None, [], []

    corr_matrix = num_df.corr(method="pearson", min_periods=5).round(3)
    spearman_matrix = num_df.corr(method="spearman", min_periods=5).round(3)
    corr_dict = corr_matrix.where(corr_matrix.notna(), None).to_dict()
    spearman_dict = spearman_matrix.where(spearman_matrix.notna(), None).to_dict()

    high_corr_pairs = []
    nonlinear_pairs = []

    cols = list(corr_matrix.columns)
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            c1, c2 = cols[i], cols[j]
            r_raw = corr_matrix.loc[c1, c2]
            s_raw = spearman_matrix.loc[c1, c2] if c1 in spearman_matrix.index and c2 in spearman_matrix.columns else np.nan
            r_val = float(r_raw) if pd.notna(r_raw) else np.nan
            s_val = float(s_raw) if pd.notna(s_raw) else np.nan

            if not np.isnan(r_val) and abs(r_val) >= 0.90:
                involves_target = bool(target_col and target_col in (c1, c2))
                is_leakage = abs(r_val) >= 0.95 or (involves_target and abs(r_val) >= 0.92)
                high_corr_pairs.append({
                    "feature_1": c1,
                    "feature_2": c2,
                    "correlation": round(r_val, 3),
                    "spearman": round(s_val, 3) if not np.isnan(s_val) else None,
                    "involves_target": involves_target,
                    "is_leakage_risk": is_leakage,
                    "severity": "danger" if is_leakage else "warning"
                })
            if not np.isnan(r_val) and not np.isnan(s_val):
                gap = abs(s_val - r_val)
                if gap >= 0.20 and abs(s_val) >= 0.50:
                    nonlinear_pairs.append({
                        "feature_1": c1,
                        "feature_2": c2,
                        "pearson": round(r_val, 3),
                        "spearman": round(s_val, 3),
                        "gap": round(gap, 3),
                    })

    high_corr_pairs.sort(key=lambda x: abs(x["correlation"]), reverse=True)
    nonlinear_pairs.sort(key=lambda x: x["gap"], reverse=True)
    return corr_dict, spearman_dict, high_corr_pairs, nonlinear_pairs


def compute_categorical_associations(
    df: pd.DataFrame,
    categorical_cols: List[str],
    max_cols: int = 8,
) -> List[Dict[str, Any]]:
    """
    Compute bias-aware Cramér's V association between pairs of categorical columns
    (cardinality 2..20, minimum 10 shared observations).
    """
    eligible = []
    for c in categorical_cols:
        if c in df.columns:
            nunique = int(df[c].dropna().nunique())
            if 2 <= nunique <= 20:
                eligible.append(c)
        if len(eligible) >= max_cols:
            break

    associations: List[Dict[str, Any]] = []
    for i in range(len(eligible)):
        for j in range(i + 1, len(eligible)):
            c1, c2 = eligible[i], eligible[j]
            pair_df = df[[c1, c2]].dropna()
            n = len(pair_df)
            if n < 10:
                continue
            table = pd.crosstab(pair_df[c1], pair_df[c2])
            if table.shape[0] < 2 or table.shape[1] < 2:
                continue
            try:
                chi2_stat, p_val, _, _ = chi2_contingency(table, correction=False)
                min_dim = min(table.shape[0] - 1, table.shape[1] - 1)
                if min_dim <= 0 or n <= 0:
                    continue
                cramers_v = float(np.sqrt(chi2_stat / (n * min_dim)))
                if cramers_v >= 0.35:
                    associations.append({
                        "feature_1": c1,
                        "feature_2": c2,
                        "cramers_v": round(min(1.0, cramers_v), 3),
                        "p_value": round(float(p_val), 5),
                        "sample_size": int(n),
                    })
            except Exception:
                continue

    associations.sort(key=lambda x: x["cramers_v"], reverse=True)
    return associations[:10]


def analyze_data_quality(df: pd.DataFrame, target_col: Optional[str] = None) -> Dict[str, Any]:
    """
    Run an end-to-end data quality audit on a pandas DataFrame.
    Returns complete structured summary for dashboards, reports, and UI rendering.
    """
    if df.empty:
        raise ValueError("Cannot perform quality analysis on an empty DataFrame.")

    n_rows, n_cols = df.shape
    total_cells = n_rows * n_cols

    # 1. Missing Values Profiling
    missing_counts = df.isna().sum()
    missing_pcts = (missing_counts / n_rows) * 100.0
    total_missing_cells = int(missing_counts.sum())
    completeness_score = round(float((1.0 - (total_missing_cells / max(total_cells, 1))) * 100.0), 2)

    col_missing_summary = {}
    cols_with_missing = []
    for col in df.columns:
        m_count = int(missing_counts[col])
        m_pct = round(float(missing_pcts[col]), 2)
        if m_count > 0:
            cols_with_missing.append(col)
        col_missing_summary[col] = {
            "missing_count": m_count,
            "missing_pct": m_pct,
            "dtype": str(df[col].dtype),
            "present_count": int(df[col].count())
        }

    # 2. Duplicate Records Analysis
    duplicate_rows = int(df.duplicated().sum())
    duplicate_pct = round(float((duplicate_rows / n_rows) * 100.0), 2)

    # 3. Column Type Classification
    column_types = detect_column_types(df)

    # 4. Statistical Summaries
    numeric_stats = {}
    categorical_stats = {}

    numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
    for col in numeric_cols:
        series = df[col].dropna()
        if len(series) > 0:
            try:
                skew_val = float(series.skew())
                skew_val = None if np.isnan(skew_val) else round(skew_val, 3)
            except Exception:
                skew_val = None

            try:
                kurt_val = float(series.kurt())
                kurt_val = None if np.isnan(kurt_val) else round(kurt_val, 3)
            except Exception:
                kurt_val = None

            numeric_stats[col] = {
                "count": int(series.count()),
                "mean": round(float(series.mean()), 4),
                "std": round(float(series.std()), 4) if len(series) > 1 else 0.0,
                "min": round(float(series.min()), 4),
                "q25": round(float(series.quantile(0.25)), 4),
                "median": round(float(series.median()), 4),
                "q75": round(float(series.quantile(0.75)), 4),
                "max": round(float(series.max()), 4),
                "skewness": skew_val,
                "kurtosis": kurt_val
            }

    non_numeric_cols = [c for c in df.columns if c not in numeric_cols]
    for col in non_numeric_cols:
        series = df[col].dropna()
        if len(series) > 0:
            val_counts = series.value_counts()
            top_val = str(val_counts.index[0]) if len(val_counts) > 0 else "N/A"
            top_freq = int(val_counts.iloc[0]) if len(val_counts) > 0 else 0
            top_pct = round(float((top_freq / len(series)) * 100.0), 2)

            categorical_stats[col] = {
                "count": int(series.count()),
                "unique": int(series.nunique()),
                "top": top_val,
                "top_freq": top_freq,
                "top_freq_pct": top_pct,
                "value_distribution": val_counts.head(10).to_dict()
            }

    # 5. Outlier Detection
    outliers = detect_outliers_iqr(df, numeric_cols)

    # 6. High Cardinality Detection
    high_cardinality = detect_high_cardinality(df, column_types.get("categorical", []))

    # 7. Correlation, Leakage & Categorical Association Analysis
    corr_matrix, spearman_matrix, high_corr_pairs, nonlinear_pairs = compute_correlations_and_leakage(
        df, numeric_cols, target_col=target_col
    )
    categorical_associations = compute_categorical_associations(df, column_types.get("categorical", []))

    # 8. Composite Health Score (0-100 deterministic heuristic)
    dup_penalty = min(20.0, duplicate_pct * 0.6)
    const_count = len(column_types.get("constant", []))
    const_penalty = min(10.0, (const_count / max(n_cols, 1)) * 20.0)
    max_outlier_pct = max([o.get("outlier_pct", 0.0) for o in outliers.values()], default=0.0)
    outlier_penalty = min(15.0, max_outlier_pct * 0.5)
    leakage_count = sum(1 for p in high_corr_pairs if p.get("is_leakage_risk"))
    leakage_penalty = min(10.0, leakage_count * 5.0)
    completeness_component = (completeness_score / 100.0) * 45.0
    health_score = round(
        max(
            0.0,
            min(
                100.0,
                completeness_component
                + (20.0 - dup_penalty)
                + (10.0 - const_penalty)
                + (15.0 - outlier_penalty)
                + (10.0 - leakage_penalty),
            ),
        ),
        1,
    )

    # Memory Usage
    memory_bytes = int(df.memory_usage(deep=True).sum())

    analysis = {
        "overview": {
            "total_rows": n_rows,
            "total_cols": n_cols,
            "total_cells": total_cells,
            "total_missing_cells": total_missing_cells,
            "missing_cells": total_missing_cells,
            "constant_columns": const_count,
            "completeness_score": completeness_score,
            "health_score": health_score,
            "duplicate_rows": duplicate_rows,
            "duplicate_pct": duplicate_pct,
            "memory_bytes": memory_bytes,
            "memory_mb": round(memory_bytes / (1024 * 1024), 2)
        },
        "missing_values": {
            "total_missing_cells": total_missing_cells,
            "columns_with_missing": cols_with_missing,
            "columns_with_missing_count": len(cols_with_missing),
            "column_summary": col_missing_summary
        },
        "column_types": column_types,
        "statistics": {
            "numeric_stats": numeric_stats,
            "categorical_stats": categorical_stats
        },
        "outliers": outliers,
        "high_cardinality": high_cardinality,
        "correlation_matrix": corr_matrix,
        "spearman_matrix": spearman_matrix,
        "high_correlation_pairs": high_corr_pairs,
        "nonlinear_pairs": nonlinear_pairs,
        "categorical_associations": categorical_associations,
    }

    # Generate recommendations & ranked automated insights based on real calculations
    analysis["recommendations"] = generate_quality_recommendations(analysis)
    analysis["automated_insights"] = generate_automated_insights(analysis, target_col=target_col)
    return analysis


def generate_automated_insights(
    analysis: Dict[str, Any],
    target_col: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Generate structured, ranked analytical insights directly from verified statistics.
    Each insight provides finding, supporting evidence, affected columns, method,
    interpretation, and explicit methodological limitation (never implying causation).
    """
    insights: List[Dict[str, Any]] = []
    overview = analysis.get("overview", {})
    col_missing = analysis.get("missing_values", {}).get("column_summary", {})
    col_types = analysis.get("column_types", {})
    num_stats = analysis.get("statistics", {}).get("numeric_stats", {})
    cat_stats = analysis.get("statistics", {}).get("categorical_stats", {})
    outliers = analysis.get("outliers", {})
    high_corr = analysis.get("high_correlation_pairs", [])
    corr_matrix = analysis.get("correlation_matrix") or {}
    nonlinear_pairs = analysis.get("nonlinear_pairs", [])
    cat_assocs = analysis.get("categorical_associations", [])

    # 1. Leakage / Extreme Collinearity
    leakage_pairs = [p for p in high_corr if p.get("is_leakage_risk")]
    if leakage_pairs:
        top = leakage_pairs[0]
        insights.append({
            "id": "leakage_collinearity",
            "category": "leakage",
            "impact_score": 96.0,
            "finding": f"Near-collinear relationship between '{top['feature_1']}' and '{top['feature_2']}'",
            "evidence": f"Pearson r = {top['correlation']} across {len(leakage_pairs)} flagged pair(s).",
            "columns": [top["feature_1"], top["feature_2"]],
            "method": "Pairwise Pearson correlation (|r| >= 0.95 threshold)",
            "interpretation": (
                "Both columns carry nearly identical linear signal, which inflates variance in linear models "
                "and risks target leakage if one variable is derived post-outcome."
            ),
            "limitation": "High correlation reflects statistical co-movement, not causation or temporal ordering; verify domain provenance before dropping.",
        })

    # 2. Strong Non-Redundant Linear Pair (0.65 <= |r| < 0.90)
    if corr_matrix:
        cols = list(corr_matrix.keys())
        best_moderate = None
        for i in range(len(cols)):
            for j in range(i + 1, len(cols)):
                c1, c2 = cols[i], cols[j]
                val = corr_matrix.get(c1, {}).get(c2)
                if val is not None and 0.65 <= abs(float(val)) < 0.90:
                    if best_moderate is None or abs(float(val)) > abs(best_moderate[2]):
                        best_moderate = (c1, c2, float(val))
        if best_moderate:
            c1, c2, r_val = best_moderate
            direction = "positive" if r_val > 0 else "negative"
            insights.append({
                "id": "strong_linear_pair",
                "category": "correlation",
                "impact_score": round(68.0 + abs(r_val) * 20.0, 1),
                "finding": f"Notable {direction} linear association between '{c1}' and '{c2}'",
                "evidence": f"Pairwise Pearson r = {round(r_val, 3)}.",
                "columns": [c1, c2],
                "method": "Pairwise Pearson product-moment correlation",
                "interpretation": f"As '{c1}' increases, '{c2}' tends to {'increase' if r_val > 0 else 'decrease'} proportionally.",
                "limitation": "Pearson r captures only linear trends, is sensitive to extreme outliers, and does not demonstrate causal influence.",
            })

    # 3. Non-Linear Monotonic Divergence (Spearman vs Pearson)
    if nonlinear_pairs:
        top_nl = nonlinear_pairs[0]
        insights.append({
            "id": "nonlinear_monotonic",
            "category": "trend",
            "impact_score": 76.0,
            "finding": f"Non-linear monotonic relationship between '{top_nl['feature_1']}' and '{top_nl['feature_2']}'",
            "evidence": f"Spearman rho = {top_nl['spearman']} vs Pearson r = {top_nl['pearson']} (gap = {top_nl['gap']}).",
            "columns": [top_nl["feature_1"], top_nl["feature_2"]],
            "method": "Spearman rank correlation vs Pearson r comparison",
            "interpretation": "Values move together monotonically in rank order, but follow a curved or outlier-skewed trajectory rather than a straight line.",
            "limitation": "Rank correlation detects monotonic association only and cannot detect U-shaped non-monotonic relationships or establish causation.",
        })

    # 4. Skewed Numeric Distribution
    skewed_cols = [
        (col, st["skewness"])
        for col, st in num_stats.items()
        if st.get("skewness") is not None and abs(st["skewness"]) >= 1.5
    ]
    skewed_cols.sort(key=lambda x: abs(x[1]), reverse=True)
    if skewed_cols:
        col, sk = skewed_cols[0]
        skew_dir = "right-skewed (long upper tail)" if sk > 0 else "left-skewed (long lower tail)"
        insights.append({
            "id": "distribution_skew",
            "category": "distribution",
            "impact_score": min(85.0, 62.0 + abs(sk) * 4.0),
            "finding": f"'{col}' has a strongly {skew_dir} distribution",
            "evidence": f"Sample skewness = {sk}; median = {num_stats[col].get('median')}, mean = {num_stats[col].get('mean')}.",
            "columns": [col],
            "method": "Sample skewness & mean/median divergence",
            "interpretation": "A small fraction of extreme values pulls the arithmetic mean away from the typical median value.",
            "limitation": "Log/power transformations should only be applied if zero/negative values and physical scale semantics allow it.",
        })

    # 5. Outlier Concentration
    significant_outliers = sorted(
        [(col, o) for col, o in outliers.items() if o.get("outlier_pct", 0) >= 3.0],
        key=lambda x: x[1]["outlier_pct"],
        reverse=True,
    )
    if significant_outliers:
        col, o = significant_outliers[0]
        insights.append({
            "id": "iqr_outliers",
            "category": "distribution",
            "impact_score": min(88.0, 60.0 + o["outlier_pct"] * 1.5),
            "finding": f"'{col}' contains {o['outlier_count']} statistical outliers ({o['outlier_pct']}%)",
            "evidence": f"Values outside Tukey fence [{o['lower_bound']}, {o['upper_bound']}] (IQR = {o['iqr']}).",
            "columns": [col],
            "method": "Interquartile Range (1.5x IQR Tukey fence)",
            "interpretation": "Extreme observations may distort linear regressions and unscaled distance metrics; tree models or RobustScaler are less affected.",
            "limitation": "IQR flags statistical extremity assuming roughly unimodal spread; legitimate heavy-tailed domain events should not be blindly deleted.",
        })

    # 6. Critical Missingness
    heavy_missing = sorted(
        [(col, m) for col, m in col_missing.items() if m.get("missing_pct", 0) >= 15.0],
        key=lambda x: x[1]["missing_pct"],
        reverse=True,
    )
    if heavy_missing:
        col, m = heavy_missing[0]
        insights.append({
            "id": "missing_concentration",
            "category": "missingness",
            "impact_score": min(94.0, 65.0 + m["missing_pct"] * 0.4),
            "finding": f"Concentrated missing data in '{col}' ({m['missing_pct']}%)",
            "evidence": f"{m['missing_count']} missing of {overview.get('total_rows', 0)} rows ({len(heavy_missing)} column(s) >= 15% missing).",
            "columns": [c for c, _ in heavy_missing[:4]],
            "method": "Column-wise null proportion audit",
            "interpretation": "Imputing high-missingness columns with a single constant/median collapses variance and can mask informative missingness.",
            "limitation": "Observed null counts alone cannot distinguish Missing Completely at Random (MCAR) from Missing Not at Random (MNAR) mechanisms.",
        })

    # 7. Categorical Dominance / Imbalance
    imbalanced = sorted(
        [
            (col, st)
            for col, st in cat_stats.items()
            if st.get("unique", 0) >= 2 and st.get("top_freq_pct", 0) >= 75.0
        ],
        key=lambda x: x[1]["top_freq_pct"],
        reverse=True,
    )
    if imbalanced:
        col, st = imbalanced[0]
        is_target = bool(target_col and target_col == col)
        insights.append({
            "id": "categorical_imbalance",
            "category": "categorical",
            "impact_score": 84.0 if is_target else 66.0,
            "finding": f"Category '{st['top']}' dominates '{col}' at {st['top_freq_pct']}% of observations",
            "evidence": f"Top count {st['top_freq']} / {st['count']} across {st['unique']} unique categories.",
            "columns": [col],
            "method": "Mode share & cardinality frequency profiling",
            "interpretation": (
                "If used as a classification target, raw accuracy can be misleading; prioritize F1-macro, PR-AUC, and class-weighted training."
                if is_target
                else "Rare categories below 5% may benefit from grouping into 'Other' to avoid sparse encoding noise."
            ),
            "limitation": "Frequency dominance does not quantify downstream predictive value of minority classes.",
        })

    # 8. Categorical Association (Cramér's V)
    if cat_assocs:
        top_ca = cat_assocs[0]
        insights.append({
            "id": "cramers_v_assoc",
            "category": "categorical",
            "impact_score": round(64.0 + top_ca["cramers_v"] * 22.0, 1),
            "finding": f"Strong categorical association between '{top_ca['feature_1']}' and '{top_ca['feature_2']}'",
            "evidence": f"Cramér's V = {top_ca['cramers_v']} (chi-square p = {top_ca['p_value']}, n = {top_ca['sample_size']}).",
            "columns": [top_ca["feature_1"], top_ca["feature_2"]],
            "method": "Chi-square contingency test with Cramér's V normalization",
            "interpretation": "Category membership in one column aligns strongly with category distribution in the other.",
            "limitation": "Cramér's V measures symmetric nominal association only and does not imply causal direction or survive sparse sub-cells reliably.",
        })

    # 9. Duplicate Rows / Constant Columns (if material)
    if overview.get("duplicate_pct", 0.0) >= 2.0:
        insights.append({
            "id": "duplicate_bias",
            "category": "quality",
            "impact_score": 78.0,
            "finding": f"{overview['duplicate_rows']} exact duplicate rows ({overview['duplicate_pct']}% of dataset)",
            "evidence": f"Exact row matches across all {overview.get('total_cols', 0)} columns.",
            "columns": [],
            "method": "Full-row duplicate scan",
            "interpretation": "Duplicate rows appearing across both train and test splits artificially inflate evaluation scores.",
            "limitation": "Repeated rows may be genuine identical events (e.g., sensor logs); confirm grain before deduplicating.",
        })

    if col_types.get("constant"):
        insights.append({
            "id": "constant_columns",
            "category": "quality",
            "impact_score": 70.0,
            "finding": f"{len(col_types['constant'])} zero-variance constant column(s) detected",
            "evidence": f"Columns with <= 1 unique non-null value: {', '.join(col_types['constant'][:4])}.",
            "columns": col_types["constant"],
            "method": "Non-null unique cardinality scan",
            "interpretation": "Constant columns carry zero predictive variance and can be safely dropped before modeling.",
            "limitation": "A column constant in the current slice might vary in future data partitions.",
        })

    insights.sort(key=lambda item: item["impact_score"], reverse=True)
    return insights[:8]


def generate_quality_recommendations(analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Generate actionable data quality recommendations and warnings from audit results.
    """
    recommendations = []
    overview = analysis["overview"]
    missing = analysis["missing_values"]
    col_types = analysis["column_types"]
    col_missing = missing["column_summary"]
    outliers = analysis.get("outliers", {})
    high_card = analysis.get("high_cardinality", {})
    high_corr = analysis.get("high_correlation_pairs", [])

    # 1. Target Leakage / Extreme Multicollinearity Risk
    leakage_pairs = [p for p in high_corr if p.get("is_leakage_risk")]
    if leakage_pairs:
        leakage_descs = [f"{p['feature_1']} & {p['feature_2']} (|r|={p['correlation']})" for p in leakage_pairs[:3]]
        recommendations.append({
            "type": "danger",
            "title": f"Potential Target Leakage or Redundant Duplication ({len(leakage_pairs)} pair(s))",
            "description": f"Near-perfect linear correlation (|r| >= 0.95) detected between: {'; '.join(leakage_descs)}. One feature may be a duplicate or direct proxy of another.",
            "action": "Inspect these pairs closely and consider dropping one to eliminate multicollinearity or prevent target leakage.",
            "columns": list(set([p['feature_1'] for p in leakage_pairs] + [p['feature_2'] for p in leakage_pairs]))
        })

    # 2. Duplicate Records Warning
    if overview["duplicate_rows"] > 0:
        recommendations.append({
            "type": "warning",
            "title": f"Duplicate Records Detected ({overview['duplicate_rows']} rows, {overview['duplicate_pct']}%)",
            "description": "Duplicate samples can cause optimistic evaluation bias and model overfitting.",
            "action": "Consider deduplicating records with `df.drop_duplicates()` before model training.",
            "columns": []
        })

    # 3. High Missingness Columns (>40%)
    critical_missing = [c for c, m in col_missing.items() if m["missing_pct"] >= 40.0]
    if critical_missing:
        recommendations.append({
            "type": "danger",
            "title": f"High Missing Values in {len(critical_missing)} Column(s) (>40%)",
            "description": f"Columns with excessive missing data: {', '.join(critical_missing)}. Simple imputation may introduce significant synthetic distortion.",
            "action": "Drop these columns or introduce explicit missingness indicator flags.",
            "columns": critical_missing
        })

    # 4. Moderate Missing Values (0% - 40%)
    moderate_missing = [c for c, m in col_missing.items() if 0 < m["missing_pct"] < 40.0]
    if moderate_missing:
        recommendations.append({
            "type": "info",
            "title": f"Manageable Missing Values in {len(moderate_missing)} Column(s)",
            "description": f"Columns: {', '.join(moderate_missing)}. Contains between 1% and 40% missing entries.",
            "action": "OpenDataLens will apply robust median imputation for numerics and mode/constant imputation for categoricals.",
            "columns": moderate_missing
        })

    # 5. Outlier Detection Alert
    high_outlier_cols = [c for c, o in outliers.items() if o["outlier_pct"] >= 3.0]
    if high_outlier_cols:
        recommendations.append({
            "type": "warning",
            "title": f"Significant Outliers in {len(high_outlier_cols)} Numerical Feature(s)",
            "description": f"Columns exceeding 3% IQR boundaries: {', '.join(high_outlier_cols)}. High-leverage outliers can distort linear models and mean-squared errors.",
            "action": "Select RobustScaler in ML Studio or apply logarithmic/quantile transformations.",
            "columns": high_outlier_cols
        })

    # 6. High Cardinality Categoricals
    if high_card:
        high_card_cols = list(high_card.keys())
        recommendations.append({
            "type": "warning",
            "title": f"High-Cardinality Categorical Features ({len(high_card_cols)})",
            "description": f"Columns: {', '.join(high_card_cols)}. High category counts can exponentially inflate feature matrix width under One-Hot Encoding.",
            "action": "Group rare categories into an 'Other' bucket, or use frequency/target encoding.",
            "columns": high_card_cols
        })

    # 7. Zero-Variance / Constant Columns
    constants = col_types.get("constant", [])
    if constants:
        recommendations.append({
            "type": "warning",
            "title": f"Zero-Variance / Constant Columns Detected ({len(constants)})",
            "description": f"Columns with single value: {', '.join(constants)}. These provide zero information gain to predictive models.",
            "action": "Exclude these columns from feature sets prior to model training.",
            "columns": constants
        })

    # 8. Potential Identifier Columns
    id_candidates = col_types.get("id_candidate", [])
    if id_candidates:
        recommendations.append({
            "type": "info",
            "title": f"Possible ID / Primary Key Columns ({len(id_candidates)})",
            "description": f"Columns: {', '.join(id_candidates)}. Unique identifiers may cause target leakage or false memorization.",
            "action": "Avoid selecting ID columns as predictive features.",
            "columns": id_candidates
        })

    # 9. Overall Completeness Praise
    if overview["completeness_score"] >= 99.0 and overview["duplicate_rows"] == 0 and not leakage_pairs:
        recommendations.append({
            "type": "success",
            "title": "High Data Quality Health Score",
            "description": f"Dataset completeness is {overview['completeness_score']}% with zero duplicate rows and no severe leakage risks.",
            "action": "The dataset is ready for machine learning feature selection and baseline modeling.",
            "columns": []
        })

    return recommendations
